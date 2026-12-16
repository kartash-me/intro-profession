# Instacart — MVP на Flask

[Публичное приложение на Amvera](https://instacart-flask-kartash.msk1.amvera.tech/) · [Репозиторий](https://github.com/kartash-me/intro-profession)

Учебный сервис показывает до десяти самых частых покупок клиента и формирует рекомендации по истории. Flask проверяет выбор клиента через CheckUserId, загружает историю из GetUserHistory и передаёт GigaChat названия товаров, категории, отделы и число заказов. В модель передаются только данные о товарах. Ввод `user_id` служит выбором клиента из учебного обезличенного набора.

## Локальный запуск

Откройте каталог `flask-app` в терминале PyCharm Professional. Для проекта используйте Python 3.12.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp -n .env.example .env
.venv/bin/python app.py
```

Для проверки интерфейса откройте `http://127.0.0.1:8000/`. Для запросов к сервисам заполните локальный `.env` по образцу и перезапустите приложение. Если `SECRET_KEY` пуст, при локальном старте создаётся временный ключ сессии. Для Amvera нужен постоянный секрет, созданный, например, командой `python3 -c 'from secrets import token_urlsafe; print(token_urlsafe(32))'`. Введите результат напрямую в секреты Amvera.

## Loginom и GigaChat

- `LOGINOM_URL` и `LOGINOM_CHECK_URL` задают адреса [GetUserHistory](https://edu.loginom.dev/lgi/rest/instacart_ws_Kartashov/GetUserHistory) и [CheckUserId](https://edu.loginom.dev/lgi/rest/instacart_ws_Kartashov/CheckUserId). Оба получают POST с JSON `{"Variables": {"user_id": 1}}`. Клиент читает строки из `DataSet.Rows`. [Схема REST](https://edu.loginom.dev/lgi/rest/instacart_ws_Kartashov/help)
- История содержит `product_name`, `aisle`, `department_rus` и целое `order_count`. CheckUserId возвращает одну строку с совпадающим `user_id` и целым `user_exists`: 1 для существующего ID и 0 для отсутствующего.
- Опубликованные учебные службы доступны без авторизации. `LOGINOM_CA_BUNDLE_FILE` позволяет указать путь к имеющемуся доверенному CA-файлу.
- `GIGAKEY` — секрет авторизации GigaChat, `GIGACHAT_CA_BUNDLE_FILE` — путь к доверенному CA-файлу при необходимости. Проверка TLS включена.

При недоступности GigaChat приложение показывает полученную историю и сообщает, что рекомендация сейчас недоступна. Локальная HTTPS-проверка подтвердила 10 товаров у клиента 1 и HTTP 404 в Flask для отсутствующего клиента 999999999. Первоначальный локальный и облачный запросы остановились на проверке цепочки сертификатов. В версии 7c4cea71 объединены существующие системный и Python CA-наборы в проверяющем TLS-контексте; сквозной запрос на Amvera для клиента 1 от 16.12.2026 успешно вернул HTTP 200, 10 товаров и реальную рекомендацию.

## Проверки и JSON API

```bash
.venv/bin/python -m unittest discover -s tests -v
```

Заглушки используются в тестах. Для проверки реальных сервисов откройте [demo_rest_api.ipynb](../demo_rest_api.ipynb) из корня репозитория и выберите интерпретатор `flask-app/.venv/bin/python`. Если IDE запрашивает ядро, установите его в это окружение через `.venv/bin/python -m pip install ipykernel` из `flask-app`. После выполнения ячеек очистите выводы перед коммитом.

`GET /healthz` проверяет, что Flask отвечает. Для запроса `POST /api/history` откройте `/`, отправьте форму `POST /login` с `user_id` и `csrf_token`, сохраните полученную cookie сессии, затем передайте новый токен из HTML формы в заголовке `X-CSRF-Token`. Успешный ответ содержит `user_id`, `products`, `prompt_text` и `recommendation`. Если история получена, а модель недоступна, ответ сохраняет `products` и содержит `error` при HTTP 200.

## Amvera

Для загрузки через интерфейс Amvera используйте содержимое `flask-app/` как корень проекта. Нужны `amvera.yml`, `gunicorn.conf.py`, `requirements.txt`, `app.py`, `business-rules.py`, `loginom.py`, `static/` и `templates/`. Файлы `index.html` и `style.css` также можно загрузить отдельно в корень проекта. При старте Gunicorn разместит их в нужных каталогах. Gunicorn слушает `0.0.0.0` на порту из `PORT` (по умолчанию 8000), `containerPort` задан как 8000. [Конфигурация Python в Amvera](https://docs.amvera.ru/applications/environments/python-pip.html)

Задайте адреса сервисов в разделе «Переменные», ключи и пароль в разделе секретов. Если GigaChat требует сертификаты Минцифры, включите `russianTrustedCa` в расширенных параметрах Python и проверьте реальный запрос после пересборки. При необходимости укажите приложению путь к доверенному CA-файлу в контейнере. [Переменные и секреты](https://docs.amvera.ru/applications/configuration/variables.html) · [Сертификаты Минцифры](https://docs.amvera.ru/general/FAQ/mincifri-cert.html)

После сборки включите публичный домен HTTPS и проверьте `/healthz`, выбор существующего и отсутствующего ID, историю и реальную рекомендацию. Для проверки преподавателем приложение должно оставаться включённым до 18 декабря 2026 года, 18:00 МСК.
