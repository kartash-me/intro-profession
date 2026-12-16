import os
from urllib.parse import urlsplit

import requests


class ServiceError(Exception):
    """A message and status suitable for an HTML or JSON response."""

    def __init__(self, message, status_code):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def fetch_rows(url: str, user_id: int) -> list[dict]:
    if type(user_id) is not int or not 1 <= user_id <= 2_147_483_647:
        raise ServiceError("Введите положительный целый user_id до 2147483647.", 400)

    try:
        endpoint = urlsplit(url)
        endpoint.port
    except ValueError:
        raise ServiceError("Некорректный адрес сервиса Loginom.", 503) from None
    if (
        endpoint.scheme != "https"
        or not endpoint.hostname
        or endpoint.username is not None
        or endpoint.query
        or endpoint.fragment
    ):
        raise ServiceError("Укажите HTTPS-адрес сервиса Loginom без секретов в URL.", 503)

    username = os.getenv("LOGINOM_USERNAME")
    password = os.getenv("LOGINOM_PASSWORD")
    if bool(username) != bool(password):
        raise ServiceError("Проверьте настройки доступа к Loginom.", 503)
    auth = (username, password) if username else None
    ca_bundle = os.getenv("LOGINOM_CA_BUNDLE_FILE") or True

    try:
        response = requests.post(
            url,
            json={"Variables": {"user_id": user_id}},
            auth=auth,
            verify=ca_bundle,
            timeout=(3, 10),
            allow_redirects=False,
        )
    except requests.Timeout:
        raise ServiceError("Loginom не ответил вовремя. Повторите запрос позже.", 504) from None
    except OSError:
        raise ServiceError("Не удалось подключиться к Loginom.", 502) from None

    if response.status_code in (401, 403):
        raise ServiceError("Loginom отклонил запрос. Проверьте настройки доступа.", 502)
    if not 200 <= response.status_code < 300:
        raise ServiceError("Loginom не смог обработать запрос.", 502)

    try:
        data = response.json()
        rows = data["DataSet"]["Rows"]
    except (ValueError, KeyError, TypeError):
        raise ServiceError("Loginom вернул ответ в неожиданном формате.", 502) from None
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ServiceError("Loginom вернул ответ в неожиданном формате.", 502)
    return rows


def check_user_id(user_id: int) -> bool:
    rows = fetch_rows(os.getenv("LOGINOM_CHECK_URL", "").strip(), user_id)
    if len(rows) == 1:
        row = rows[0]
        returned_id = row.get("user_id")
        indicator = row.get("user_exists")
        if (
            type(returned_id) is int and returned_id == user_id
            and type(indicator) is int and indicator in (0, 1)
        ):
            return indicator == 1
    raise ServiceError("CheckUserId вернул ответ в неожиданном формате.", 502)
