"""
Отправка алерт-уведомлений в Telegram через Bot API.

Использует шаблон сообщения из технического задания (п. 7.2).
Поддерживает HTML-разметку и отправку в несколько чатов.
Соблюдает задержку между сообщениями для предотвращения rate limit.
"""

import asyncio
import logging
from datetime import datetime, timezone
from typing import List, Dict, Any

import httpx

logger = logging.getLogger(__name__)

# Шаблон сообщения алерта (из ТЗ п. 7.2)
ALERT_TEMPLATE = (
    "🚨 <b>ROI ALERT — ExoClick</b>\n\n"
    "📋 <b>Кампания:</b> {campaign_name} (ID: {campaign_id})\n"
    "📉 <b>Падение ROI:</b> {drop_pct:.1f}%\n\n"
    "💰 <b>ROI предыдущего часа ({prev_hour}:00 UTC):</b> {roi_prev:.2f}%\n"
    "💸 <b>ROI текущего часа ({curr_hour}:00 UTC):</b> {roi_current:.2f}%\n\n"
    "📊 <b>Детали текущего часа:</b>\n"
    "  • Расходы (Cost): ${cost_current:.4f}\n"
    "  • Доход (Revenue): ${revenue_current:.4f}\n"
    "  • Показы: {impressions:,}\n"
    "  • Клики: {clicks:,}\n\n"
    "⏰ <b>Время проверки:</b> {check_time} UTC"
)


class TelegramAlertSender:
    """
    Асинхронный отправитель алертов в Telegram.

    Используется как контекстный менеджер:
        async with TelegramAlertSender(token, chat_ids) as sender:
            await sender.send_alert(alert_data)
    """

    def __init__(
        self,
        bot_token: str,
        chat_ids: List[int],
        min_delay: float = 1.0,
    ):
        """
        Параметры:
            bot_token: токен Telegram-бота от @BotFather
            chat_ids: список ID чатов/каналов для отправки
            min_delay: минимальная задержка (сек) между отправками в один чат
        """
        self.bot_token = bot_token
        self.chat_ids = chat_ids
        self.min_delay = min_delay
        self._client: httpx.AsyncClient = httpx.AsyncClient(timeout=15.0)

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self._client.aclose()

    def _build_message(self, alert: Dict[str, Any]) -> str:
        """
        Формирует HTML-сообщение для Telegram по шаблону из ТЗ (п. 7.2).

        Параметры:
            alert: словарь с данными алерта

        Возвращает:
            Строку с HTML-разметкой для отправки в Telegram
        """
        check_time = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")

        return ALERT_TEMPLATE.format(
            campaign_name=alert["campaign_name"],
            campaign_id=alert["campaign_id"],
            drop_pct=alert["drop_pct"],
            prev_hour=alert["prev_hour"],
            roi_prev=alert["roi_prev"],
            curr_hour=alert["curr_hour"],
            roi_current=alert["roi_current"],
            cost_current=alert["cost_current"],
            revenue_current=alert["revenue_current"],
            impressions=alert["impressions"],
            clicks=alert["clicks"],
            check_time=check_time,
        )

    async def send_alert(self, alert: Dict[str, Any]) -> Dict[int, bool]:
        """
        Отправляет алерт во все указанные чаты.

        Параметры:
            alert: словарь с данными алерта (см. roi_calculator.process_campaigns)

        Возвращает:
            Словарь {chat_id: успешно_ли_отправлено}.
            Если отправка во все чаты успешна — все значения True.
        """
        message = self._build_message(alert)
        results: Dict[int, bool] = {}

        for idx, chat_id in enumerate(self.chat_ids):
            # Задержка между отправками (кроме первой) для соблюдения rate limit
            if idx > 0:
                await asyncio.sleep(self.min_delay)

            try:
                response = await self._client.post(
                    f"https://api.telegram.org/bot{self.bot_token}/sendMessage",
                    json={
                        "chat_id": chat_id,
                        "text": message,
                        "parse_mode": "HTML",
                        "disable_web_page_preview": True,
                    },
                )

                if response.status_code == 200:
                    results[chat_id] = True
                    logger.info(
                        "Алерт отправлен в чат %s (кампания %d)",
                        chat_id, alert["campaign_id"],
                    )
                else:
                    results[chat_id] = False
                    logger.error(
                        "Ошибка отправки алерта в чат %s: HTTP %s — %s",
                        chat_id, response.status_code, response.text,
                    )

            except Exception as e:
                results[chat_id] = False
                logger.exception(
                    "Исключение при отправке алерта в чат %s: %s",
                    chat_id, e,
                )

        return results

    # =========================================================================
    # Управление списком получателей (динамическое добавление через /start)
    # =========================================================================

    def add_chat_id(self, chat_id: int):
        """
        Добавляет chat_id в список получателей алертов.

        Если chat_id уже есть в списке — ничего не делает.

        Параметры:
            chat_id: Telegram chat ID нового подписчика
        """
        if chat_id not in self.chat_ids:
            self.chat_ids.append(chat_id)
            logger.info("Чат %s добавлен в список получателей алертов", chat_id)

    def remove_chat_id(self, chat_id: int):
        """
        Удаляет chat_id из списка получателей алертов.

        Параметры:
            chat_id: Telegram chat ID для удаления
        """
        if chat_id in self.chat_ids:
            self.chat_ids.remove(chat_id)
            logger.info("Чат %s удалён из списка получателей алертов", chat_id)

    def set_chat_ids(self, chat_ids: List[int]):
        """
        Устанавливает полный список получателей алертов.

        Параметры:
            chat_ids: новый список Telegram chat ID
        """
        self.chat_ids = list(chat_ids)
        logger.info(
            "Список получателей алертов обновлён: %d чатов",
            len(self.chat_ids),
        )

    async def close(self):
        """Закрывает HTTP-клиент."""
        if self._client:
            await self._client.aclose()
            self._client = None
