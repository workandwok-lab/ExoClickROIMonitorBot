"""
Обработчик входящих сообщений Telegram.

Проверяет каждого отправителя на соответствие белому списку (access_control).
- Если пользователь в ALLOWED_USERS и пишет /start → подписывает его на алерты
- Если пользователь не в ALLOWED_USERS → отправляет сообщение-отказ

Работает в фоновом режиме: периодически опрашивает getUpdates
и обрабатывает новые сообщения.
"""

import asyncio
import logging
from typing import Optional, Callable, Coroutine, Any

import httpx

from bot.access_control import is_user_allowed, SECRET_MESSAGE

logger = logging.getLogger(__name__)

# Интервал между опросами getUpdates (в секундах)
POLL_INTERVAL = 3.0

# Приветственное сообщение для авторизованного пользователя после /start
WELCOME_MESSAGE = (
    "✅ Доступ предоставлен!\n\n"
    "Теперь вы будете получать уведомления о падении ROI "
    "по кампаниям ExoClick.\n\n"
    "📊 Проверка происходит каждый час в 00 минут UTC."
)


class TelegramMessageHandler:
    """
    Фоновый обработчик входящих сообщений Telegram.

    Запускается как asyncio-задача в main.py.
    Опрашивает getUpdates раз в POLL_INTERVAL секунд.

    При получении /start:
      - Если пользователь в ALLOWED_USERS → вызывает on_authorized(chat_id)
        и отправляет приветствие
      - Если нет → отправляет SECRET_MESSAGE
    """

    def __init__(
        self,
        bot_token: str,
        on_authorized: Optional[
            Callable[[int], Coroutine[Any, Any, None]]
        ] = None,
        storage: Optional[Any] = None,
    ):
        """
        Параметры:
            bot_token: токен Telegram-бота от @BotFather
            on_authorized: колбэк, вызываемый при успешной авторизации
                           пользователя через /start (получает chat_id)
            storage: хранилище БД (для загрузки списка активных чатов)
        """
        self.bot_token = bot_token
        self.on_authorized = on_authorized
        self.storage = storage
        self._client: Optional[httpx.AsyncClient] = httpx.AsyncClient(
            timeout=30.0,
        )
        # Смещение для getUpdates (чтобы не обрабатывать одно сообщение дважды)
        self._offset: Optional[int] = None
        self._running = False

    async def _get_updates(self) -> list:
        """Получить новые сообщения от Telegram API с автоматическим повтором.

        * Делает запрос `getUpdates` с `timeout=5` (long‑polling).
        * При `ConnectTimeout`/`ReadTimeout` повторяет запрос до трёх раз.
        * После трёх подряд‑ошибок закрывает текущий `httpx.AsyncClient`
          и создаёт новый – это избавляет от «залипающих» соединений в пуле.
        * Возвращает список обновлений, либо пустой список, если всё‑равно не удалось.
        """
        max_attempts = 3
        for attempt in range(1, max_attempts + 1):
            params = {"timeout": 5}
            if self._offset is not None:
                params["offset"] = self._offset
            try:
                response = await self._client.get(
                    f"https://api.telegram.org/bot{self.bot_token}/getUpdates",
                    params=params,
                )
                if response.status_code == 200:
                    data = response.json()
                    if data.get("ok"):
                        return data.get("result", [])
                else:
                    logger.error(
                        "Ошибка getUpdates: HTTP %s — %s",
                        response.status_code, response.text,
                    )
            except (httpx.ConnectTimeout, httpx.ReadTimeout) as e:
                logger.warning(
                    "Telegram getUpdates попытка %d/%d завершилась %s",
                    attempt, max_attempts, e.__class__.__name__,
                )
                if attempt == max_attempts:
                    # Последний провал – пересоздаём клиент, чтобы избавиться от «залипающего» соединения
                    await self._client.aclose()
                    self._client = httpx.AsyncClient(timeout=30.0)
                    logger.error("Создан новый httpx‑клиент после %d неудач getUpdates", max_attempts)
                else:
                    await asyncio.sleep(5)  # небольшая пауза перед повтором
            except Exception as e:
                logger.exception("Неожиданная ошибка при получении обновлений: %s", e)
                break
        return []

    async def _send_message(self, chat_id: int, text: str):
        """
        Отправляет текстовое сообщение в чат.

        Параметры:
            chat_id: ID чата
            text: текст сообщения
        """
        try:
            response = await self._client.post(
                f"https://api.telegram.org/bot{self.bot_token}/sendMessage",
                json={
                    "chat_id": chat_id,
                    "text": text,
                },
            )

            if response.status_code == 200:
                logger.debug("Сообщение отправлено в чат %s", chat_id)
            else:
                logger.error(
                    "Ошибка отправки сообщения в чат %s: HTTP %s — %s",
                    chat_id, response.status_code, response.text,
                )

        except Exception as e:
            logger.exception(
                "Ошибка при отправке сообщения в чат %s: %s",
                chat_id, e,
            )

    async def _handle_authorized_start(self, user_id: int, chat: dict):
        """
        Обрабатывает /start от авторизованного пользователя.

        1. Вызывает колбэк on_authorized (добавляет в список рассылки)
        2. Отправляет приветственное сообщение

        Параметры:
            user_id: Telegram user ID
            chat: объект чата из update
        """
        logger.info(
            "Авторизованный пользователь %s запустил бота",
            user_id,
        )

        # Вызываем колбэк для добавления в список рассылки
        if self.on_authorized:
            await self.on_authorized(user_id)

        # Отправляем приветствие
        await self._send_message(user_id, WELCOME_MESSAGE)

    async def _handle_unauthorized(self, user_id: int, chat: dict):
        """
        Обрабатывает сообщение от неавторизованного пользователя.

        1. Логирует инцидент
        2. Отправляет SECRET_MESSAGE

        Параметры:
            user_id: Telegram user ID
            chat: объект чата из update
        """
        username = chat.get("username", "без username")
        logger.warning(
            "Неавторизованный пользователь: ID=%s, username=%s",
            user_id,
            username,
        )
        await self._send_message(user_id, SECRET_MESSAGE)

    async def poll_once(self):
        """
        Один цикл опроса: получить новые обновления, обработать каждое.

        Для каждого сообщения:
        1. Если текст == /start:
           - Авторизован → подписать и приветствовать
           - Не авторизован → отказать
        2. Любое другое сообщение от неавторизованного → отказать
        """
        updates = await self._get_updates()

        for update in updates:
            update_id = update.get("update_id")
            if update_id is not None:
                self._offset = update_id + 1

            message = update.get("message")
            if not message:
                continue

            chat = message.get("chat")
            if not chat:
                continue

            user_id = chat.get("id")
            if user_id is None:
                continue

            text = (message.get("text") or "").strip()

            if is_user_allowed(user_id):
                if text == "/start":
                    await self._handle_authorized_start(user_id, chat)
                else:
                    logger.debug(
                        "Сообщение от авторизованного %s: %s",
                        user_id, text[:50],
                    )
            else:
                await self._handle_unauthorized(user_id, chat)

    async def run_forever(self):
        """
        Бесконечный цикл опроса входящих сообщений.

        Запускается как фоновая asyncio-задача.
        Останавливается вызовом stop() или закрытием клиента.
        """
        self._running = True
        logger.info(
            "Запуск обработчика входящих сообщений "
            "(интервал опроса: %s сек)",
            POLL_INTERVAL,
        )

        while self._running:
            try:
                await self.poll_once()
            except Exception as e:
                logger.exception(
                    "Критическая ошибка в цикле обработки сообщений: %s",
                    e,
                )
                await asyncio.sleep(POLL_INTERVAL * 2)

            await asyncio.sleep(POLL_INTERVAL)

    def stop(self):
        """Останавливает цикл опроса."""
        self._running = False
        logger.info("Остановка обработчика входящих сообщений...")

    async def close(self):
        """Закрывает HTTP-клиент."""
        self.stop()
        if self._client:
            await self._client.aclose()
            self._client = None
            logger.debug("HTTP-клиент обработчика сообщений закрыт")
