"""
Асинхронный клиент для работы с ExoClick Public API v2.

Реализует:
- Аутентификацию (POST /v2/login) с получением Bearer Token
- Автоматическое продление токена при ответе 401
- Получение списка активных кампаний с пагинацией (GET /v2/campaigns)
- Получение почасовой статистики (POST /v2/statistics/a/campaign)
- Обработку rate limit (429) с custom исключением
- Защиту от деления на ноль
"""

import asyncio
import logging
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional

import httpx

logger = logging.getLogger(__name__)


# =============================================================================
# Исключения для ExoClick API
# =============================================================================


class ExoClickAPIError(Exception):
    """Базовое исключение для ошибок ExoClick API."""


class ExoClickAuthError(ExoClickAPIError):
    """Ошибка аутентификации — неверный API токен или логин/пароль."""


class ExoClickRateLimitError(ExoClickAPIError):
    """Превышен лимит запросов к API (HTTP 429)."""


# =============================================================================
# Клиент ExoClick API
# =============================================================================


class ExoClickClient:
    """
    Асинхронный клиент для ExoClick API v2.

    Используется как контекстный менеджер:
        async with ExoClickClient(api_token) as client:
            campaigns = await client.get_campaigns()

    При входе в контекст автоматически выполняет логин.
    При ответе 401 — выполняет повторный логин и повторяет запрос (1 раз).
    При ответе 429 — выбрасывает ExoClickRateLimitError.
    """

    def __init__(
        self,
        api_token: str,
        base_url: str = "https://api.exoclick.com/v2",
    ):
        """
        Параметры:
            api_token: постоянный API Token из ExoClick Dashboard
            base_url: базовый URL API (по умолчанию https://api.exoclick.com/v2)
        """
        self.api_token = api_token
        self.base_url = base_url.rstrip("/")
        self.bearer_token: Optional[str] = None
        self._client: Optional[httpx.AsyncClient] = None

    async def __aenter__(self):
        """Вход в контекстный менеджер — создание HTTP-клиента и логин."""
        self._client = httpx.AsyncClient(timeout=30.0)
        await self._login()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Выход из контекстного менеджера — закрытие HTTP-клиента."""
        if self._client:
            await self._client.aclose()
            self._client = None

    # -------------------------------------------------------------------------
    # Аутентификация
    # -------------------------------------------------------------------------

    async def _login(self) -> str:
        """
        Получает Bearer Token через POST /v2/login.

        Использует api_token из конфигурации.

        Возвращает:
            Строку Bearer Token

        Исключения:
            ExoClickAuthError: если аутентификация не удалась
        """
        url = f"{self.base_url}/login"
        payload = {"api_token": self.api_token}

        logger.debug("Выполнение аутентификации: POST %s", url)

        response = await self._client.post(url, json=payload)

        if response.status_code == 200:
            data = response.json()
            self.bearer_token = data["token"]
            logger.info("Успешно получен Bearer Token")
            return self.bearer_token
        else:
            raise ExoClickAuthError(
                f"Ошибка аутентификации: HTTP {response.status_code} — {response.text}"
            )

    # -------------------------------------------------------------------------
    # Базовый HTTP-запрос
    # -------------------------------------------------------------------------

    async def _request(
        self,
        method: str,
        endpoint: str,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Базовый метод для HTTP-запросов к ExoClick API.

        Автоматически:
        - Добавляет заголовки Authorization, Content-Type, Accept
        - При ответе 401: выполняет повторный логин и повторяет запрос (1 раз)
        - При ответе 429: выбрасывает ExoClickRateLimitError
        - При остальных ошибках: выбрасывает ExoClickAPIError

        Параметры:
            method: HTTP-метод (GET, POST, etc.)
            endpoint: путь эндпоинта (например, /campaigns)
            **kwargs: дополнительные параметры для httpx.AsyncClient.request

        Возвращает:
            Словарь с JSON-ответом от API
        """
        if not self._client:
            raise ExoClickAPIError("HTTP-клиент не инициализирован")

        url = f"{self.base_url}{endpoint}"
        headers = kwargs.pop("headers", {})
        headers["Authorization"] = f"Bearer {self.bearer_token}"
        headers["Content-Type"] = "application/json"
        headers["Accept"] = "application/json"

        # Первая попытка запроса
        response = await self._client.request(
            method, url, headers=headers, **kwargs
        )

        # Если 401 — токен истёк, перелогиниться и повторить один раз
        if response.status_code == 401:
            logger.warning(
                "Получен 401 Unauthorized, выполняем перелогин и повтор запроса"
            )
            await self._login()
            headers["Authorization"] = f"Bearer {self.bearer_token}"
            response = await self._client.request(
                method, url, headers=headers, **kwargs
            )

        # 429 — превышен лимит запросов
        if response.status_code == 429:
            raise ExoClickRateLimitError(
                f"Превышен лимит запросов (HTTP 429): {response.text}"
            )

        # Любой другой не-200 ответ
        if response.status_code != 200:
            raise ExoClickAPIError(
                f"Ошибка API: HTTP {response.status_code} — {response.text}"
                f"\nURL: {method} {url}"
            )

        return response.json()

    # -------------------------------------------------------------------------
    # Получение кампаний
    # -------------------------------------------------------------------------

    async def get_campaigns(self) -> List[Dict[str, Any]]:
        """
        Получает список всех активных кампаний с обработкой пагинации.

        API limit=100, поэтому при >100 кампаний выполняются
        дополнительные запросы с увеличенным offset.

        Возвращает:
            Список словарей: [{"id": int, "name": str}, ...]

        Исключения:
            ExoClickAPIError: при ошибках API
        """
        campaigns = []
        offset = 0
        limit = 100

        logger.info("Запрос списка активных кампаний...")

        while True:
            data = await self._request(
                "GET",
                "/campaigns",
                params={"status": 1, "limit": limit, "offset": offset},
            )

            # ВНИМАНИЕ: ExoClick API v2 возвращает кампании в поле "result"
            # в виде объекта {id: campaign_data, ...}, а НЕ в поле "data"
            result_dict = data.get("result", {})

            if not isinstance(result_dict, dict):
                logger.error(
                    "Неожиданный формат ответа API: поле 'result' не является словарём. "
                    "Тип: %s, содержимое: %s",
                    type(result_dict).__name__, str(result_dict)[:200],
                )
                break

            batch = list(result_dict.values())
            campaigns.extend(batch)

            logger.debug(
                "Загружено кампаний: %d (offset=%d, limit=%d)",
                len(batch), offset, limit,
            )

            # Пагинация: если получили меньше, чем limit — это последняя страница
            if len(batch) < limit:
                break

            offset += limit

        logger.info("Всего получено кампаний (всех статусов): %d", len(campaigns))

        # Извлекаем только нужные поля для активных кампаний
        result = [
            {"id": c["id"], "name": c["name"]}
            for c in campaigns
            if c.get("status") == 1
        ]

        logger.info("Из них активных (status=1): %d", len(result))
        return result

    # -------------------------------------------------------------------------
    # Получение статистики
    # -------------------------------------------------------------------------

    async def get_statistics(
        self,
        target_date: str,
        hour: int,
        campaign_ids: Optional[List[int]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Запрашивает почасовую статистику через GET /statistics/a/campaign.

        Использует query-параметры для фильтрации по дате, часу и кампаниям.
        Ответ API (v2): {"result": [{"idcampaign": "...", "cost": ...}], "request_metadata": {...}}
        Выполняет пагинацию, если общее количество записей превышает лимит.

        Параметры:
            target_date: дата в формате YYYY-MM-DD
            hour: час UTC (0-23)
            campaign_ids: опциональный список ID кампаний для фильтрации

        Возвращает:
            Список словарей с полями:
                campaign_id (int), cost (float), revenue (float),
                impressions (int), clicks (int)

        Исключения:
            ExoClickRateLimitError: при превышении лимита запросов
            ExoClickAPIError: при других ошибках API
        """
        params: Dict[str, Any] = {
            "date_from": target_date,
            "date_to": target_date,
            "hour[]": [hour],
            "limit": 500,
            "offset": 0,
        }

        # Если передан список кампаний — фильтруем по ним
        if campaign_ids:
            params["campaign_id[]"] = campaign_ids

        all_stats: List[Dict[str, Any]] = []

        logger.debug(
            "Запрос статистики: дата=%s, час=%d, кампаний=%s, лимит=%d",
            target_date, hour,
            str(len(campaign_ids)) if campaign_ids else "все",
            params["limit"],
        )

        while True:
            data = await self._request("GET", "/statistics/a/campaign", params=params)

            raw_results = data.get("result", [])

            for entry in raw_results:
                all_stats.append({
                    "campaign_id": int(entry["idcampaign"]),
                    "cost": float(entry.get("cost") or 0),
                    "revenue": float(entry.get("conversion_value") or 0),
                    "impressions": int(entry.get("impressions") or 0),
                    "clicks": int(entry.get("clicks") or 0),
                })

            # Пагинация: проверяем, есть ли ещё страницы
            meta = data.get("request_metadata", {})
            total = meta.get("count", 0) if meta else 0
            fetched = params["offset"] + len(raw_results)

            logger.debug(
                "Получено %d записей статистики (всего: %d)",
                len(raw_results), total,
            )

            if fetched >= total:
                break

            params["offset"] = fetched

        logger.debug(
            "Статистика за %s час %02d:00: всего %d записей",
            target_date, hour, len(all_stats),
        )

        return all_stats
