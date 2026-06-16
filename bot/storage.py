"""
Работа с SQLite базой данных через aiosqlite.

Содержит три таблицы:
1. roi_history — история значений ROI по кампаниям (хранится 7 дней)
2. alert_log — журнал отправленных алертов (хранится 90 дней)
3. bot_state — служебные состояния бота (ключ-значение)
"""

import json
import logging
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any, Tuple

import aiosqlite

logger = logging.getLogger(__name__)


class Storage:
    """
    Управление SQLite базой данных.

    Предоставляет асинхронные методы для:
    - Инициализации схемы БД
    - Сохранения и чтения истории ROI
    - Сохранения и чтения лога алертов
    - Управления состоянием бота (key-value store)
    - Очистки устаревших записей
    """

    def __init__(self, db_path: str):
        """
        Параметры:
            db_path: путь к файлу SQLite (например, ./roi_bot.db)
        """
        self.db_path = db_path
        self._conn: Optional[aiosqlite.Connection] = None

    async def init_db(self):
        """
        Инициализация таблиц и индексов базы данных.
        Вызывается один раз при запуске бота.
        """
        self._conn = await aiosqlite.connect(self.db_path)
        self._conn.row_factory = aiosqlite.Row

        await self._conn.executescript("""
            -- Таблица истории ROI по кампаниям
            CREATE TABLE IF NOT EXISTS roi_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                campaign_id INTEGER NOT NULL,
                campaign_name TEXT,
                hour_utc INTEGER NOT NULL,
                date_utc DATE NOT NULL,
                cost REAL DEFAULT 0,
                revenue REAL DEFAULT 0,
                impressions INTEGER DEFAULT 0,
                clicks INTEGER DEFAULT 0,
                roi_value REAL DEFAULT 0,
                created_at DATETIME DEFAULT (datetime('now'))
            );

            -- Таблица лога отправленных алертов
            CREATE TABLE IF NOT EXISTS alert_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                campaign_id INTEGER NOT NULL,
                campaign_name TEXT,
                alert_time_utc DATETIME NOT NULL,
                roi_prev REAL,
                roi_current REAL,
                drop_pct REAL,
                telegram_sent BOOLEAN DEFAULT 0,
                error_message TEXT
            );

            -- Таблица состояния бота (ключ-значение)
            CREATE TABLE IF NOT EXISTS bot_state (
                key TEXT PRIMARY KEY,
                value TEXT,
                updated_at DATETIME DEFAULT (datetime('now'))
            );

            -- Индексы для ускорения запросов
            CREATE INDEX IF NOT EXISTS idx_roi_campaign_hour
                ON roi_history(campaign_id, date_utc, hour_utc);
            CREATE INDEX IF NOT EXISTS idx_alert_time
                ON alert_log(alert_time_utc);
            CREATE INDEX IF NOT EXISTS idx_roi_created
                ON roi_history(created_at);
        """)

        await self._conn.commit()
        logger.info("База данных инициализирована: %s", self.db_path)

    async def save_roi_records(self, records: List[Dict[str, Any]]):
        """
        Сохраняет записи ROI за текущий час в таблицу roi_history.

        Параметры:
            records: список словарей с полями:
                - campaign_id, campaign_name, hour_utc, date_utc,
                  cost, revenue, impressions, clicks, roi_value
        """
        if not records:
            return

        await self._conn.executemany(
            """INSERT INTO roi_history
               (campaign_id, campaign_name, hour_utc, date_utc,
                cost, revenue, impressions, clicks, roi_value)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                (
                    r["campaign_id"],
                    r["campaign_name"],
                    r["hour_utc"],
                    r["date_utc"],
                    r.get("cost", 0),
                    r.get("revenue", 0),
                    r.get("impressions", 0),
                    r.get("clicks", 0),
                    r.get("roi_value", 0.0),
                )
                for r in records
            ],
        )
        await self._conn.commit()
        logger.debug("Сохранено %d записей ROI", len(records))

    async def get_roi_for_hour(
        self, campaign_id: int, date_utc: str, hour_utc: int
    ) -> Optional[Dict[str, Any]]:
        """
        Возвращает запись ROI для кампании за конкретный час.

        Параметры:
            campaign_id: ID кампании
            date_utc: дата в формате YYYY-MM-DD
            hour_utc: час UTC (0-23)

        Возвращает:
            Словарь с данными или None, если запись не найдена
        """
        cursor = await self._conn.execute(
            """SELECT * FROM roi_history
               WHERE campaign_id = ? AND date_utc = ? AND hour_utc = ?
               LIMIT 1""",
            (campaign_id, date_utc, hour_utc),
        )
        row = await cursor.fetchone()
        return dict(row) if row else None

    async def get_last_roi(self, campaign_id: int) -> Optional[Dict[str, Any]]:
        """
        Возвращает последнюю запись ROI для кампании (по времени создания).

        Параметры:
            campaign_id: ID кампании

        Возвращает:
            Словарь с данными или None
        """
        cursor = await self._conn.execute(
            """SELECT * FROM roi_history
               WHERE campaign_id = ?
               ORDER BY created_at DESC
               LIMIT 1""",
            (campaign_id,),
        )
        row = await cursor.fetchone()
        return dict(row) if row else None

    async def save_alert(self, alert_data: Dict[str, Any]) -> int:
        """
        Сохраняет запись об алерте в таблицу alert_log.

        Параметры:
            alert_data: словарь с полями:
                - campaign_id, campaign_name, alert_time_utc,
                  roi_prev, roi_current, drop_pct,
                  telegram_sent, error_message (опционально)

        Возвращает:
            ID созданной записи
        """
        cursor = await self._conn.execute(
            """INSERT INTO alert_log
               (campaign_id, campaign_name, alert_time_utc,
                roi_prev, roi_current, drop_pct,
                telegram_sent, error_message)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                alert_data["campaign_id"],
                alert_data["campaign_name"],
                alert_data["alert_time_utc"],
                alert_data["roi_prev"],
                alert_data["roi_current"],
                alert_data["drop_pct"],
                alert_data.get("telegram_sent", False),
                alert_data.get("error_message"),
            ),
        )
        await self._conn.commit()
        alert_id = cursor.lastrowid
        logger.debug("Сохранён алерт ID=%d для кампании %d", alert_id, alert_data["campaign_id"])
        return alert_id

    async def get_last_alert(
        self, campaign_id: int,
    ) -> Optional[Dict[str, Any]]:
        """
        Возвращает последний алерт для кампании (по времени).

        Параметры:
            campaign_id: ID кампании

        Возвращает:
            Словарь с данными алерта или None
        """
        cursor = await self._conn.execute(
            """SELECT * FROM alert_log
               WHERE campaign_id = ?
               ORDER BY alert_time_utc DESC
               LIMIT 1""",
            (campaign_id,),
        )
        row = await cursor.fetchone()
        return dict(row) if row else None

    async def get_bot_state(self, key: str) -> Optional[str]:
        """
        Получает значение состояния бота по ключу.

        Параметры:
            key: ключ (например, 'last_run_utc', 'bearer_token')

        Возвращает:
            Значение строкой или None, если ключ не найден
        """
        cursor = await self._conn.execute(
            "SELECT value FROM bot_state WHERE key = ?", (key,)
        )
        row = await cursor.fetchone()
        return row["value"] if row else None

    async def set_bot_state(self, key: str, value: str):
        """
        Устанавливает значение состояния бота (UPSERT).

        Если ключ существует — обновляет значение и updated_at.
        Если ключа нет — создаёт новую запись.

        Параметры:
            key: ключ
            value: значение
        """
        await self._conn.execute(
            """INSERT INTO bot_state (key, value, updated_at)
               VALUES (?, ?, datetime('now'))
               ON CONFLICT(key) DO UPDATE SET
                   value = excluded.value,
                   updated_at = datetime('now')""",
            (key, value),
        )
        await self._conn.commit()

    # =========================================================================
    # Управление списком активных чатов (подписчики, прошедшие /start)
    # =========================================================================

    ACTIVE_CHATS_KEY = "active_chat_ids"

    async def save_active_chat_ids(self, chat_ids: List[int]):
        """
        Сохраняет список ID чатов, которые подписаны на алерты.

        Вызывается после каждого добавления нового подписчика через /start.
        Список хранится в bot_state в виде JSON-строки.

        Параметры:
            chat_ids: список Telegram chat_id активных подписчиков
        """
        await self.set_bot_state(
            self.ACTIVE_CHATS_KEY,
            json.dumps(chat_ids),
        )
        logger.info(
            "Список активных чатов сохранён: %d подписчиков",
            len(chat_ids),
        )

    async def load_active_chat_ids(self) -> List[int]:
        """
        Загружает список ID чатов, подписанных на алерты.

        Возвращает:
            Список Telegram chat_id или пустой список, если ещё нет подписчиков
        """
        raw = await self.get_bot_state(self.ACTIVE_CHATS_KEY)
        if raw:
            try:
                return json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                logger.warning(
                    "Ошибка парсинга списка активных чатов: %s", raw,
                )
                return []
        return []

    async def cleanup_old_records(self) -> Tuple[int, int]:
        """
        Очищает устаревшие записи:
        - alert_log старше 90 дней
        - roi_history старше 7 дней

        Выполняется в конце каждого цикла проверки.
        Фактическая очистка БД от записей, которые старше указанных сроков.

        Возвращает:
            Кортеж (удалено_из_alert_log, удалено_из_roi_history)
        """
        now = datetime.utcnow()

        # Очистка alert_log старше 90 дней
        cutoff_alerts = (now - timedelta(days=90)).isoformat()
        cursor = await self._conn.execute(
            "DELETE FROM alert_log WHERE alert_time_utc < ?",
            (cutoff_alerts,),
        )
        deleted_alerts = cursor.rowcount

        # Очистка roi_history старше 7 дней
        cutoff_roi = (now - timedelta(days=7)).isoformat()
        cursor = await self._conn.execute(
            "DELETE FROM roi_history WHERE created_at < ?",
            (cutoff_roi,),
        )
        deleted_roi = cursor.rowcount

        await self._conn.commit()

        if deleted_alerts > 0 or deleted_roi > 0:
            logger.info(
                "Очистка БД: удалено %d записей алертов, %d записей ROI",
                deleted_alerts, deleted_roi,
            )

        return deleted_alerts, deleted_roi

    async def close(self):
        """Закрывает соединение с базой данных."""
        if self._conn:
            await self._conn.close()
            self._conn = None
            logger.debug("Соединение с БД закрыто")
