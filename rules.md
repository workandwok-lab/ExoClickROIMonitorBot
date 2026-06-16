ТЕХНИЧЕСКОЕ ЗАДАНИЕ
ExoClick ROI Monitor Bot
Автоматический мониторинг ROI рекламных кампаний
с алертами в Telegram

Параметр	Значение
Версия документа	1.0
Дата составления	Май 2026
Внешний API	ExoClick Public API v2.0
Base URL API	https://api.exoclick.com/v2
Язык реализации	Python 3.10+ (рекомендован)
Триггер алерта	Падение ROI > 30% по сравнению с предыдущим часом
Канал уведомлений	Telegram Bot (Bot API)
Расписание проверок	Каждый час (cron / scheduler)

1. Общее описание системы
Бот предназначен для автоматического почасового мониторинга показателя ROI (Return on Investment) по всем активным рекламным кампаниям рекламодателя в системе ExoClick. При обнаружении падения ROI более чем на 30% относительно показателя предыдущего часа бот отправляет алерт-уведомление в указанный Telegram-чат.

1.1 Ключевые функции
•	Каждый час запрашивать статистику по всем активным кампаниям через ExoClick API v2
•	Вычислять ROI по каждой кампании на основе данных за текущий и предыдущий час
•	Сравнивать текущий ROI с сохранённым значением предыдущего часа
•	При падении ROI > 30% — отправлять алерт в Telegram с деталями по кампании
•	Хранить историю значений ROI для каждой кампании (минимум последние 48 часов)
•	Логировать все API-запросы, ошибки и отправленные уведомления

1.2 Формула расчёта ROI
ROI вычисляется по стандартной формуле на основе данных статистики из ExoClick:

Формула ROI
ROI = ((Revenue - Cost) / Cost) × 100%  Где:   Revenue  = суммарный доход от конверсий за час (поле: revenue из статистики)   Cost     = суммарные расходы на показы за час (поле: cost из статистики)  Если Cost = 0 — ROI считается нулевым (деление на ноль не допускается).

2. Аутентификация в ExoClick API
ExoClick API v2 использует двухэтапную аутентификацию: постоянный API Token и временный Bearer Token. Все запросы к статистике и кампаниям выполняются только с Bearer Token.

2.1 Шаг 1 — Получение Bearer Token
Эндпоинт
POST https://api.exoclick.com/v2/login
Заголовки запроса
Заголовок	Значение	Обязателен
Content-Type	application/json	Да

Тело запроса (JSON) — вариант с API Token
{   "api_token": "YOUR_PERMANENT_API_TOKEN" }
Тело запроса (JSON) — вариант с логином/паролем
{   "username": "YOUR_USERNAME",   "password": "YOUR_PASSWORD" }
Успешный ответ (200 OK)
{   "token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9..." }
Переменные для хранения
Переменная	Источник	Описание
BEARER_TOKEN	response.token	Временный токен для всех последующих запросов
TOKEN_OBTAINED_AT	datetime.now()	Время получения токена (для контроля срока жизни)

Важно: управление токеном
Bearer Token является временным. Рекомендуется получать новый токен перед каждым циклом проверки (раз в час) или при получении ответа 401 Unauthorized от любого эндпоинта. API Token хранить в переменных окружения (.env файл), не в коде.

2.2 Использование Bearer Token в запросах
Обязательный заголовок для всех последующих запросов
Заголовок	Значение
Authorization	Bearer {BEARER_TOKEN}
Content-Type	application/json
Accept	application/json

3. Получение списка активных кампаний
Перед запросом статистики необходимо получить актуальный список активных кампаний рекламодателя. Этот список используется для последующей фильтрации статистики.

3.1 Эндпоинт получения кампаний
GET https://api.exoclick.com/v2/campaigns
Заголовки
Заголовок	Значение
Authorization	Bearer {BEARER_TOKEN}
Accept	application/json

Query-параметры запроса
Параметр	Значение	Описание
status	1	Только активные кампании (1 = active)
limit	100	Количество записей на страницу (макс. 100)
offset	0	Смещение для пагинации (увеличивать на 100)

Пример запроса
GET https://api.exoclick.com/v2/campaigns?status=1&limit=100&offset=0
Структура ответа — извлекаемые поля
Поле в ответе	Тип	Описание	Использование
data[].id	integer	Уникальный ID кампании	Ключ для хранения ROI, фильтр в статистике
data[].name	string	Название кампании	Отображение в Telegram-алерте
data[].status	integer	Статус: 1=active	Фильтрация только активных
meta.total	integer	Общее количество кампаний	Управление пагинацией

Пагинация
Если meta.total > 100, необходимо выполнить дополнительные запросы, увеличивая offset на 100 до тех пор, пока все кампании не будут получены. Пример: при 250 кампаниях — 3 запроса с offset=0, offset=100, offset=200.

Результирующая структура для хранения
active_campaigns = [   { id: 12345, name: 'Campaign Alpha' },   { id: 67890, name: 'Campaign Beta' },   ... ]

4. Запрос почасовой статистики (ROI-метрики)
Статистика запрашивается через Global Statistics API. Запрос выполняется методом POST с JSON-телом. Для расчёта ROI необходимы поля: campaign_id, cost (расходы) и revenue (доход от конверсий).

4.1 Эндпоинт статистики рекламодателя
POST https://api.exoclick.com/v2/statistics/a/campaign
Заголовки
Заголовок	Значение
Authorization	Bearer {BEARER_TOKEN}
Content-Type	application/json
Accept	application/json

4.2 Тело запроса — текущий час
Запрос за ТЕКУЩИЙ час (H): от начала текущего часа до его конца.
{   "group_by": ["campaign_id", "hour"],   "filter": {     "date_from": "YYYY-MM-DD",     "date_to":   "YYYY-MM-DD",     "hour":      [H],     "campaign_id": [id1, id2, id3, ...]   },   "projection": ["campaign_id", "cost", "revenue", "impressions", "clicks"],   "totals": 0,   "timezone": "UTC" }

Описание параметров запроса
Параметр	Тип	Значение / Пример	Описание
group_by	array	["campaign_id", "hour"]	Группировка по кампании и часу
filter.date_from	string	"2026-05-28"	Текущая дата в формате YYYY-MM-DD
filter.date_to	string	"2026-05-28"	Та же дата (один день)
filter.hour	array[int]	[14]	Текущий час UTC (0–23)
filter.campaign_id	array[int]	[123, 456]	IDs всех активных кампаний
projection	array	["cost","revenue",...]	Поля для возврата в ответе
timezone	string	"UTC"	Всегда UTC для корректного сравнения часов
totals	integer	0	Не добавлять итоговую строку

4.3 Тело запроса — предыдущий час
Запрос за ПРЕДЫДУЩИЙ час (H-1): аналогичная структура, но с hour = [H-1]. При H=0 (полночь) — date_from/date_to смещается на предыдущие сутки, hour = [23].
{   "group_by": ["campaign_id", "hour"],   "filter": {     "date_from": "YYYY-MM-DD",   // предыдущий день, если H=0     "date_to":   "YYYY-MM-DD",     "hour":      [H-1],           // предыдущий час     "campaign_id": [id1, id2, ...]   },   "projection": ["campaign_id", "cost", "revenue", "impressions", "clicks"],   "totals": 0,   "timezone": "UTC" }

4.4 Структура ответа — извлекаемые поля
Поле в ответе	Тип	Описание
data[].campaign_id	integer	ID кампании (ключ для сопоставления)
data[].cost	float	Расходы на показы за час (Cost) — знаменатель ROI
data[].revenue	float	Доход от конверсий за час (Revenue) — числитель ROI
data[].impressions	integer	Кол-во показов (для логирования и контекста)
data[].clicks	integer	Кол-во кликов (для логирования и контекста)

Важно: revenue vs conversions
Поле revenue представляет монетизируемый доход от конверсий (если настроен conversion tracking в ExoClick). Если трекинг конверсий не подключён, revenue будет равен 0 и ROI всегда будет отрицательным. Перед запуском бота необходимо убедиться, что conversion tracking активирован для всех отслеживаемых кампаний.

5. Логика расчёта и сравнения ROI
5.1 Алгоритм обработки (псевдокод)
1.	Получить Bearer Token (POST /v2/login)
2.	Получить список активных кампаний (GET /v2/campaigns?status=1)
3.	Определить текущий час H и текущую дату D (UTC)
4.	Запросить статистику за текущий час H (POST /v2/statistics/a/campaign)
5.	Запросить статистику за предыдущий час H-1 (POST /v2/statistics/a/campaign)
6.	Для каждой кампании из списка активных:
◦	Найти запись в данных текущего часа по campaign_id
◦	Найти запись в данных предыдущего часа по campaign_id
◦	Рассчитать ROI_current = (revenue_current - cost_current) / cost_current × 100
◦	Рассчитать ROI_prev = (revenue_prev - cost_prev) / cost_prev × 100
◦	Если cost = 0 → ROI = 0 (защита от деления на ноль)
◦	Вычислить delta = ROI_current - ROI_prev
◦	Если ROI_prev != 0: drop_pct = (delta / |ROI_prev|) × 100
◦	Если drop_pct <= -30% → отправить Telegram-алерт
7.	Сохранить текущие ROI-значения в хранилище (для следующего цикла)
8.	Записать лог выполнения цикла
9.	Ожидать следующего часа

5.2 Граничные случаи
Ситуация	Поведение бота
cost = 0 (нет расходов)	ROI = 0, алерт не отправляется
revenue = 0 (нет дохода)	ROI = -100%, нормальный расчёт
Кампания новая (нет данных за H-1)	Пропустить кампанию, сохранить текущий ROI как базовый
API вернул ошибку 401	Перелогиниться, повторить запрос (1 раз)
API вернул ошибку 429 (rate limit)	Ожидать 60 секунд, повторить
API вернул ошибку 5xx	Логировать, пропустить цикл, уведомить администратора
Кампания стала неактивной	Удалить из хранилища, не обрабатывать
drop_pct = -30.0%	Алерт НЕ отправляется (порог строго > 30%)
drop_pct = -30.01%	Алерт отправляется

6. Структура хранения данных
Для персистентности между запусками (перезагрузка сервиса, сбои) данные хранятся в SQLite базе данных (или Redis — по выбору разработчика).

6.1 Таблица: roi_history
Колонка	Тип	Описание
id	INTEGER PRIMARY KEY	Автоинкремент
campaign_id	INTEGER NOT NULL	ID кампании из ExoClick
campaign_name	TEXT	Название кампании (кешируется)
hour_utc	INTEGER NOT NULL	Час UTC (0–23)
date_utc	DATE NOT NULL	Дата UTC (YYYY-MM-DD)
cost	REAL	Расходы за данный час
revenue	REAL	Доход за данный час
impressions	INTEGER	Показы за данный час
clicks	INTEGER	Клики за данный час
roi_value	REAL	Рассчитанный ROI (%)
created_at	DATETIME	Время записи в БД

6.2 Таблица: alert_log
Колонка	Тип	Описание
id	INTEGER PRIMARY KEY	Автоинкремент
campaign_id	INTEGER NOT NULL	ID кампании
campaign_name	TEXT	Название кампании
alert_time_utc	DATETIME NOT NULL	Время отправки алерта
roi_prev	REAL	ROI предыдущего часа (%)
roi_current	REAL	ROI текущего часа (%)
drop_pct	REAL	Процент падения (отрицательное значение)
telegram_sent	BOOLEAN	Успешно ли отправлен Telegram-алерт
error_message	TEXT	Ошибка при отправке (если была)

6.3 Таблица: bot_state
Колонка	Тип	Описание
key	TEXT PRIMARY KEY	Ключ параметра
value	TEXT	Значение параметра
updated_at	DATETIME	Время последнего обновления
Хранимые ключи: last_run_utc (время последнего успешного цикла), bearer_token (кешированный токен), token_expires_at (время истечения токена).

7. Telegram-уведомления
7.1 Эндпоинт Telegram Bot API
POST https://api.telegram.org/bot{BOT_TOKEN}/sendMessage
Тело запроса
Параметр	Значение	Описание
chat_id	{TELEGRAM_CHAT_ID}	ID чата/канала из конфигурации
text	см. шаблон ниже	Текст сообщения с HTML-разметкой
parse_mode	HTML	Режим форматирования
disable_web_page_preview	true	Отключить предпросмотр ссылок

7.2 Шаблон сообщения алерта
🚨 <b>ROI ALERT — ExoClick</b>  📋 <b>Кампания:</b> {campaign_name} (ID: {campaign_id}) 📉 <b>Падение ROI:</b> {drop_pct:.1f}%  💰 <b>ROI предыдущего часа ({prev_hour}:00 UTC):</b> {roi_prev:.2f}% 💸 <b>ROI текущего часа ({curr_hour}:00 UTC):</b> {roi_current:.2f}%  📊 <b>Детали текущего часа:</b>   • Расходы (Cost): ${cost_current:.4f}   • Доход (Revenue): ${revenue_current:.4f}   • Показы: {impressions}   • Клики: {clicks}  ⏰ <b>Время проверки:</b> {check_time} UTC

Пример реального алерта
🚨 ROI ALERT — ExoClick  📋 Кампания: Summer Promo 2026 (ID: 12345) 📉 Падение ROI: -45.3%  💰 ROI предыдущего часа (13:00 UTC): 22.50% 💸 ROI текущего часа (14:00 UTC): 12.30%  📊 Детали текущего часа:   • Расходы: $8.4200   • Доход: $10.3600   • Показы: 142,000   • Клики: 890  ⏰ Время проверки: 2026-05-28 14:05:12 UTC

7.3 Параметры конфигурации Telegram
Переменная окружения	Описание
TELEGRAM_BOT_TOKEN	Токен бота (получить у @BotFather)
TELEGRAM_CHAT_ID	ID чата или канала для алертов (может быть несколько через запятую)

8. Конфигурация приложения
8.1 Переменные окружения (.env)
Переменная	Обязательна	Описание
EXOCLICK_API_TOKEN	Да	Постоянный API Token из ExoClick Dashboard
TELEGRAM_BOT_TOKEN	Да	Токен Telegram-бота от @BotFather
TELEGRAM_CHAT_ID	Да	ID чата для алертов (напр. -100123456789)
ROI_DROP_THRESHOLD	Нет	Порог падения ROI в % (по умолчанию: 30)
CHECK_INTERVAL_MINUTES	Нет	Интервал проверки в минутах (по умолчанию: 60)
TIMEZONE	Нет	Таймзона для дат (по умолчанию: UTC)
DB_PATH	Нет	Путь к SQLite файлу (по умолчанию: ./roi_bot.db)
LOG_LEVEL	Нет	Уровень логирования (INFO / DEBUG / ERROR)
LOG_FILE	Нет	Путь к файлу лога (по умолчанию: ./roi_bot.log)
EXOCLICK_API_BASE_URL	Нет	Base URL (по умолчанию: https://api.exoclick.com/v2)

9. Обработка ошибок и Rate Limiting
9.1 HTTP-коды ответов ExoClick API
HTTP-код	Значение	Действие бота
200 OK	Успешный запрос	Обработать данные
400 Bad Request	Неверные параметры запроса	Логировать тело ошибки, пропустить цикл
401 Unauthorized	Bearer Token истёк	Перелогиниться (POST /login), повторить 1 раз
403 Forbidden	Нет прав доступа	Логировать, отправить admin-алерт в Telegram
404 Not Found	Ресурс не найден	Логировать, пропустить кампанию
429 Too Many Requests	Превышен rate limit	Ожидать 60 сек, повторить запрос
5xx Server Error	Ошибка сервера ExoClick	Логировать, пропустить цикл, уведомить

9.2 Rate Limiting ExoClick API
ExoClick применяет ограничения частоты запросов. Рекомендуемые меры:
•	Между запросами к /statistics добавлять задержку 1-2 секунды
•	При ответе 429 — exponential backoff: 60с → 120с → 240с (макс. 3 попытки)
•	Батчинг campaign_id в одном запросе статистики (не делать отдельный запрос на каждую кампанию)
•	Кешировать список активных кампаний — обновлять раз в час, не при каждом запросе статистики

10. Технический стек и архитектура
10.1 Рекомендуемый стек
Компонент	Технология	Обоснование
Язык	Python 3.10+	Богатая экосистема для HTTP, scheduling, БД
HTTP-клиент	httpx / requests	Async-поддержка, удобная обработка ответов
Планировщик	APScheduler / cron	Надёжное почасовое расписание
База данных	SQLite / Redis	SQLite — простота; Redis — для кластерных deployments
Telegram	python-telegram-bot / httpx	Отправка сообщений через Bot API
Конфигурация	python-dotenv	Управление переменными окружения
Логирование	logging (stdlib)	Стандартный модуль, ротация через RotatingFileHandler
Контейнеризация	Docker + docker-compose	Изолированная среда, простой деплой

10.2 Структура проекта
exoclick-roi-bot/ ├── bot/ │   ├── __init__.py │   ├── main.py             # Точка входа, планировщик │   ├── exoclick_api.py     # Клиент ExoClick API (auth, campaigns, stats) │   ├── roi_calculator.py   # Логика расчёта ROI и детекции падений │   ├── telegram_alerts.py  # Отправка алертов в Telegram │   ├── storage.py          # Работа с БД (SQLite) │   └── config.py           # Загрузка конфигурации из .env ├── .env.example            # Шаблон конфигурации ├── requirements.txt ├── Dockerfile ├── docker-compose.yml └── README.md

10.3 Диаграмма потока данных
Каждый час планировщик запускает следующую цепочку:

Почасовой цикл
1. Scheduler (cron) → запуск цикла 2. exoclick_api.py → POST /v2/login → получить Bearer Token 3. exoclick_api.py → GET /v2/campaigns?status=1 → список активных кампаний 4. exoclick_api.py → POST /v2/statistics/a/campaign (час H) → текущая статистика 5. exoclick_api.py → POST /v2/statistics/a/campaign (час H-1) → прошлая статистика 6. roi_calculator.py → расчёт ROI для каждой кампании 7. roi_calculator.py → сравнение с предыдущим ROI из storage.py 8. При падении > 30% → telegram_alerts.py → POST api.telegram.org/sendMessage 9. storage.py → сохранение текущих ROI и алертов в БД 10. Ожидание следующего часа

11. Требования к деплою и запуску
11.1 Минимальные требования к серверу
Параметр	Минимум	Рекомендовано
CPU	1 vCPU	2 vCPU
RAM	256 MB	512 MB
Диск	1 GB	5 GB (для логов и БД)
ОС	Ubuntu 20.04+	Ubuntu 22.04 LTS
Python	3.10+	3.11+
Сеть	Исходящий HTTPS (443)	Исходящий HTTPS (443)

11.2 Запуск через Docker
# Сборка и запуск docker-compose up -d  # Просмотр логов docker-compose logs -f roi-bot  # Остановка docker-compose down

11.3 Мониторинг работы бота
•	Heartbeat-сообщение в Telegram раз в 24 часа — "Бот работает нормально, последняя проверка: HH:MM UTC"
•	Алерт в Telegram при пропуске 2 и более циклов подряд
•	Логи ротируются ежедневно, хранятся 30 дней
•	Таблица alert_log очищается от записей старше 90 дней
•	Таблица roi_history очищается от записей старше 7 дней

12. Сводная таблица эндпоинтов ExoClick API
#	Метод	Эндпоинт	Назначение	Auth
1	POST	/v2/login	Получение Bearer Token	API Token в body
2	GET	/v2/campaigns	Список активных кампаний	Bearer Token
3	POST	/v2/statistics/a/campaign	Статистика рекламодателя за час H	Bearer Token
4	POST	/v2/statistics/a/campaign	Статистика рекламодателя за час H-1	Bearer Token

Примечание для разработчика
Интерактивная документация ExoClick API (Swagger UI) доступна по адресу: https://api.exoclick.com/v2/docs — для авторизации требуется аккаунт ExoClick. Дополнительная документация: https://docs.exoclick.com/docs/api-manual-overview/ и https://docs.exoclick.com/docs/api-manual-global-stats/

