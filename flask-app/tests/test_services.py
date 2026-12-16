import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import requests

import app as web
import loginom


HISTORY_URL = "https://loginom.example/learning/GetUserHistory"
CHECK_URL = "https://loginom.example/learning/CheckUserId"
PRODUCT = {
    "product_name": "Banana",
    "department_rus": "овощи и фрукты",
    "aisle": "fresh fruits",
    "order_count": 4,
}


class LoginomTests(unittest.TestCase):
    def setUp(self):
        config = patch.dict(os.environ, {"LOGINOM_CHECK_URL": CHECK_URL}, clear=True)
        history_url = patch.object(web.rules, "LOGINOM_URL", HISTORY_URL)
        post = patch("loginom.requests.post", autospec=True)
        for patcher in (config, history_url, post):
            self.addCleanup(patcher.stop)
        config.start()
        history_url.start()
        self.post = post.start()

    def respond(self, rows):
        self.post.return_value = Mock(status_code=200)
        self.post.return_value.json.return_value = {"DataSet": {"Rows": rows}}

    def test_history_posts_selected_id_as_integer_and_returns_products(self):
        self.respond([PRODUCT])
        self.assertEqual(web.rules.get_user_history(17), [PRODUCT])
        args, kwargs = self.post.call_args
        self.assertEqual(args, (HISTORY_URL,))
        self.assertEqual(kwargs["json"], {"Variables": {"user_id": 17}})
        self.assertIs(kwargs["verify"], True)
        self.assertFalse(kwargs["allow_redirects"])
        self.assertTrue(kwargs["timeout"])

    def test_check_result_distinguishes_existing_and_missing_user(self):
        for rows, expected in (
            ([{"user_id": 17, "user_exists": 1}], True),
            ([{"user_id": 17, "user_exists": 0}], False),
        ):
            with self.subTest(rows=rows):
                self.respond(rows)
                self.assertIs(loginom.check_user_id(17), expected)
        args, kwargs = self.post.call_args
        self.assertEqual(args, (CHECK_URL,))
        self.assertEqual(kwargs["json"], {"Variables": {"user_id": 17}})

    def test_check_mismatched_identifier_is_an_upstream_error(self):
        self.respond([{"user_id": 18, "user_exists": 1}])
        with self.assertRaises(loginom.ServiceError) as raised:
            loginom.check_user_id(17)
        self.assertEqual(raised.exception.status_code, 502)

    def test_invalid_history_schema_is_an_upstream_error(self):
        for schema in ({}, {"DataSet": {"Rows": "invalid"}}, {"DataSet": {"Rows": [{}]}}):
            with self.subTest(schema=schema):
                self.post.return_value = Mock(status_code=200)
                self.post.return_value.json.return_value = schema
                with self.assertRaises(loginom.ServiceError) as raised:
                    web.rules.get_user_history(17)
                self.assertEqual(raised.exception.status_code, 502)

    def test_timeout_does_not_expose_transport_diagnostics(self):
        self.post.side_effect = requests.exceptions.Timeout("private diagnostics")
        with self.assertRaises(loginom.ServiceError) as raised:
            web.rules.get_user_history(17)
        self.assertEqual(raised.exception.status_code, 504)
        self.assertNotIn("private diagnostics", str(raised.exception))

    def test_missing_check_endpoint_does_not_call_transport(self):
        os.environ.pop("LOGINOM_CHECK_URL", None)
        with self.assertRaises(loginom.ServiceError) as raised:
            loginom.check_user_id(17)
        self.assertEqual(raised.exception.status_code, 503)
        self.post.assert_not_called()

    def test_http_and_embedded_credentials_are_rejected_before_transport(self):
        endpoints = (
            "http://loginom.example/learning/GetUserHistory",
            "https://demo@Loginom.example/learning/GetUserHistory",
        )
        for endpoint in endpoints:
            with self.subTest(endpoint=endpoint):
                with patch.object(web.rules, "LOGINOM_URL", endpoint):
                    with self.assertRaises(loginom.ServiceError) as raised:
                        web.rules.get_user_history(17)
                self.assertEqual(raised.exception.status_code, 503)
        self.post.assert_not_called()


class BusinessRulesTests(unittest.TestCase):
    def test_prompt_uses_purchase_data_without_user_identifier(self):
        products_text = web.rules.build_products_text([PRODUCT])
        for expected in ("Banana", "fresh fruits", "овощи и фрукты", "4"):
            self.assertIn(expected, products_text)

        model = Mock()
        model.invoke.return_value = SimpleNamespace(content="Попробуйте добавить йогурт.")
        with patch.object(web.rules, "llm", model):
            prompt, result = web.rules.ask_gigachat(987654321, products_text)
        self.assertIn(products_text, prompt)
        self.assertNotIn("987654321", prompt)
        model.invoke.assert_called_once()
        messages = model.invoke.call_args.args[0]
        self.assertNotIn("987654321", "\n".join(message.content for message in messages))
        self.assertEqual(result, "Попробуйте добавить йогурт.")

    def test_model_without_text_causes_an_upstream_error(self):
        model = Mock()
        model.invoke.return_value = SimpleNamespace(content="   ")
        with patch.object(web.rules, "llm", model):
            with self.assertRaises(loginom.ServiceError) as raised:
                web.rules.ask_gigachat(17, "Banana")
        self.assertEqual(raised.exception.status_code, 502)
