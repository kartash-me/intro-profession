import unittest
from unittest.mock import patch

import app as web
from loginom import ServiceError


PRODUCT = {
    "product_name": "Banana",
    "aisle": "fresh fruits",
    "department_rus": "овощи и фрукты",
    "order_count": 4,
}


class FlaskAppTests(unittest.TestCase):
    def setUp(self):
        self.app = web.create_app({"TESTING": True, "SECRET_KEY": "test-key-only"})
        self.client = self.app.test_client()

        for target in (
            "app.check_user_id",
            "app.rules.get_user_history",
            "app.rules.build_products_text",
            "app.rules.ask_gigachat",
        ):
            patcher = patch(target, autospec=True)
            mock = patcher.start()
            self.addCleanup(patcher.stop)
            setattr(self, target.rsplit(".", 1)[-1], mock)

        self.check_user_id.return_value = True
        self.get_user_history.return_value = [PRODUCT]
        self.build_products_text.return_value = "1. Banana, заказов: 4"
        self.ask_gigachat.return_value = ("Промпт с Banana", "Попробуйте добавить йогурт")

    def token(self):
        with self.client.session_transaction() as session:
            return session["csrf_token"]

    def login(self, user_id="17"):
        self.client.get("/")
        return self.client.post("/login", data={"user_id": user_id, "csrf_token": self.token()})

    def test_home_and_health_are_available_without_upstreams(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(self.token(), response.get_data(as_text=True))
        self.assertEqual(self.client.get("/healthz").status_code, 200)
        self.check_user_id.assert_not_called()
        self.get_user_history.assert_not_called()
        self.ask_gigachat.assert_not_called()

    def test_history_requires_a_session(self):
        self.assertEqual(self.client.post("/history").status_code, 403)
        response = self.client.post("/api/history")
        self.assertEqual(response.status_code, 403)
        self.assertIn("error", response.get_json())
        self.get_user_history.assert_not_called()

    def test_post_rejects_missing_and_invalid_csrf(self):
        self.client.get("/")
        for payload in ({"user_id": "17"}, {"user_id": "17", "csrf_token": "wrong"}):
            with self.subTest(payload=payload):
                self.assertEqual(self.client.post("/login", data=payload).status_code, 400)
        self.check_user_id.assert_not_called()
        self.login()
        self.assertEqual(self.client.post("/history").status_code, 400)
        self.assertEqual(self.client.post("/api/history").status_code, 400)
        self.assertEqual(self.client.post("/logout").status_code, 400)
        self.get_user_history.assert_not_called()

    def test_invalid_identifier_does_not_call_loginom(self):
        for invalid_id in ("", "0", "-1", "1.5", "1e2", "²", "9" * 100):
            with self.subTest(user_id=invalid_id):
                self.assertEqual(self.login(invalid_id).status_code, 400)
        self.check_user_id.assert_not_called()

    def test_unknown_identifier_creates_no_session(self):
        self.check_user_id.return_value = False
        response = self.login("23")
        self.assertEqual(response.status_code, 404)
        self.check_user_id.assert_called_once_with(23)
        with self.client.session_transaction() as session:
            self.assertNotIn("user_id", session)

    def test_json_history_uses_session_identifier_and_returns_full_result(self):
        response = self.login()
        self.assertIn(response.status_code, (200, 302, 303))
        self.check_user_id.assert_called_once_with(17)
        response = self.client.post(
            "/api/history",
            json={"user_id": 99},
            headers={"X-CSRF-Token": self.token()},
        )
        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertEqual(body["user_id"], 17)
        self.assertEqual(body["products"], [PRODUCT])
        self.assertEqual(body["prompt_text"], "Промпт с Banana")
        self.assertEqual(body["recommendation"], "Попробуйте добавить йогурт")
        self.get_user_history.assert_called_once_with(17)
        self.build_products_text.assert_called_once_with([PRODUCT])
        self.ask_gigachat.assert_called_once_with(17, "1. Banana, заказов: 4")

    def test_browser_escapes_upstream_product_and_recommendation_content(self):
        self.login()
        self.get_user_history.return_value = [{**PRODUCT, "product_name": "<script>product</script>"}]
        self.ask_gigachat.return_value = ("Промпт", "<script>recommendation</script>")
        response = self.client.post("/history", data={"csrf_token": self.token()})
        self.assertEqual(response.status_code, 200)
        page = response.get_data(as_text=True)
        self.assertIn("&lt;script&gt;product&lt;/script&gt;", page)
        self.assertIn("&lt;script&gt;recommendation&lt;/script&gt;", page)

    def test_empty_history_skips_the_model(self):
        self.login()
        self.get_user_history.return_value = []
        response = self.client.post("/api/history", headers={"X-CSRF-Token": self.token()})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["products"], [])
        self.ask_gigachat.assert_not_called()

    def test_upstream_login_failure_creates_no_session(self):
        self.check_user_id.side_effect = ServiceError("Loginom не ответил вовремя", 504)
        self.assertEqual(self.login().status_code, 504)
        with self.client.session_transaction() as session:
            self.assertNotIn("user_id", session)

    def test_model_failure_leaves_history_visible(self):
        self.login()
        self.ask_gigachat.side_effect = ServiceError("GigaChat не ответил вовремя", 504)
        response = self.client.post("/history", data={"csrf_token": self.token()})
        page = response.get_data(as_text=True)
        self.assertIn("Banana", page)
        self.assertIn("GigaChat не ответил вовремя", page)

    def test_api_distinguishes_history_failure_from_model_failure(self):
        self.login()
        headers = {"X-CSRF-Token": self.token()}
        self.ask_gigachat.side_effect = ServiceError("GigaChat недоступен", 503)
        partial_response = self.client.post("/api/history", headers=headers)
        self.assertEqual(partial_response.status_code, 200)
        partial_result = partial_response.get_json()
        self.assertEqual(partial_result["products"], [PRODUCT])
        self.assertIsNone(partial_result["recommendation"])
        self.assertEqual(partial_result["error"], "GigaChat недоступен")

        self.ask_gigachat.reset_mock()
        self.get_user_history.side_effect = ServiceError("Loginom недоступен", 502)
        failed_response = self.client.post("/api/history", headers=headers)
        self.assertEqual(failed_response.status_code, 502)
        self.assertEqual(failed_response.get_json(), {"error": "Loginom недоступен"})
        self.ask_gigachat.assert_not_called()

    def test_logout_revokes_access_to_history(self):
        self.login()
        self.client.post("/logout", data={"csrf_token": self.token()})
        self.assertEqual(self.client.post("/api/history").status_code, 403)
        self.get_user_history.assert_not_called()
