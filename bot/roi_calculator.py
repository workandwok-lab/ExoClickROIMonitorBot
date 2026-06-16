"""
Логика расчёта ROI и детекции критических падений.

Содержит:
- calculate_roi() — расчёт ROI по формуле из ТЗ
- build_roi_map() — построение словаря для быстрого поиска
- process_campaigns() — основной обработчик: сравнение, алерты
"""

import logging
from typing import List, Dict, Any, Tuple

from bot.storage import Storage

logger = logging.getLogger(__name__)


def calculate_roi(cost: float, revenue: float) -> float:
    """
    Рассчитывает ROI по формуле из технического задания.

    Формула:
        ROI = ((Revenue - Cost) / Cost) × 100%

    Если Cost = 0, возвращает 0.0 (защита от деления на ноль).

    Параметры:
        cost: суммарные расходы на показы за час
        revenue: суммарный доход от конверсий за час

    Возвращает:
        ROI в процентах (например, 25.5 означает 25.5%)
    """
    if cost == 0:
        return 0.0
    return ((revenue - cost) / cost) * 100.0


def build_roi_map(
    stats: List[Dict[str, Any]],
) -> Dict[int, Dict[str, float]]:
    """
    Строит словарь {campaign_id: данные} из списка статистики.

    Удобно для быстрого доступа к данным кампании по её ID.
    Все None-значения заменяются на 0.

    Параметры:
        stats: список записей статистики от ExoClick API

    Возвращает:
        Словарь вида:
        {
            campaign_id: {
                "cost": float,
                "revenue": float,
                "impressions": int,
                "clicks": int,
            }
        }
    """
    roi_map: Dict[int, Dict[str, float]] = {}
    for entry in stats:
        cid = entry.get("campaign_id")
        if cid is not None:
            roi_map[cid] = {
                "cost": float(entry.get("cost") or 0),
                "revenue": float(entry.get("revenue") or 0),
                "impressions": int(entry.get("impressions") or 0),
                "clicks": int(entry.get("clicks") or 0),
            }
    return roi_map


async def process_campaigns(
    campaigns: List[Dict[str, Any]],
    current_stats: List[Dict[str, Any]],
    prev_stats: List[Dict[str, Any]],
    current_hour: int,
    current_date: str,
    prev_hour: int,
    prev_date: str,
    storage: Storage,
    threshold: float = 30.0,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """
    Обрабатывает все активные кампании: рассчитывает ROI за текущий и
    предыдущий час, сравнивает показатели и генерирует алерты.

    Алгоритм (согласно ТЗ п. 5.1):
    1. Для каждой кампании найти данные текущего и предыдущего часа
    2. Рассчитать ROI_current и ROI_prev
    3. Вычислить процент падения: drop_pct = ((ROI_curr - ROI_prev) / |ROI_prev|) * 100
    4. Если drop_pct <= -threshold — сгенерировать алерт
    5. Если cost = 0 — ROI = 0, алерт не отправляется
    6. Если кампания новая (нет данных за H-1) — сохранить ROI, не сравнивать

    Параметры:
        campaigns: список активных кампаний [{"id": int, "name": str}, ...]
        current_stats: статистика за текущий час H
        prev_stats: статистика за предыдущий час H-1
        current_hour: номер текущего часа UTC (0-23)
        current_date: дата текущего часа (YYYY-MM-DD)
        prev_hour: номер предыдущего часа UTC
        prev_date: дата предыдущего часа
        storage: экземпляр Storage для работы с БД (не используется напрямую,
                но может понадобиться для расширения функциональности)
        threshold: порог падения ROI в процентах (по умолчанию 30%)

    Возвращает:
        Кортеж (alerts, roi_records):
        - alerts: список алертов для отправки в Telegram
        - roi_records: список записей для сохранения в БД
    """
    current_map = build_roi_map(current_stats)
    prev_map = build_roi_map(prev_stats)

    alerts: List[Dict[str, Any]] = []
    roi_records: List[Dict[str, Any]] = []

    for campaign in campaigns:
        cid = campaign["id"]
        cname = campaign["name"]

        # --- Данные текущего часа ---
        curr_data = current_map.get(cid)

        if not curr_data:
            # Нет данных за текущий час — сохраняем нулевую запись
            logger.debug(
                "Кампания %d (%s): нет данных за текущий час %s %d:00",
                cid, cname, current_date, current_hour,
            )
            roi_records.append(_make_roi_record(
                cid, cname, current_hour, current_date,
                0, 0, 0, 0, 0.0,
            ))
            continue

        cost_current = curr_data["cost"]
        revenue_current = curr_data["revenue"]
        roi_current = calculate_roi(cost_current, revenue_current)

        # --- Данные предыдущего часа ---
        prev_data = prev_map.get(cid)

        # Сохраняем текущую запись в любом случае
        roi_records.append(_make_roi_record(
            cid, cname, current_hour, current_date,
            cost_current, revenue_current,
            curr_data["impressions"], curr_data["clicks"],
            roi_current,
        ))

        if not prev_data:
            # Кампания новая — нет данных за предыдущий час
            logger.info(
                "Кампания %d (%s): нет данных за предыдущий час %s %d:00, "
                "пропускаем сравнение",
                cid, cname, prev_date, prev_hour,
            )
            continue

        cost_prev = prev_data["cost"]
        revenue_prev = prev_data["revenue"]
        roi_prev = calculate_roi(cost_prev, revenue_prev)

        # --- Расчёт падения ---
        if roi_prev != 0:
            delta = roi_current - roi_prev
            drop_pct = (delta / abs(roi_prev)) * 100.0
        else:
            # Если предыдущий ROI был 0, падение считается нулевым
            # (нельзя определить процент относительно нуля)
            drop_pct = 0.0

        logger.debug(
            "Кампания %d (%s): ROI_prev=%.2f%%, ROI_curr=%.2f%%, drop=%.2f%%",
            cid, cname, roi_prev, roi_current, drop_pct,
        )

        # --- Фильтр: алерт только при cost > $0.50 за час ---
        # Кампании с мусорным трафиком (cost <= 50 центов) игнорируются,
        # так как их ROI скачет хаотично и даёт ложные срабатывания.
        if cost_current <= 0.50:
            logger.debug(
                "Кампания %d (%s): cost=$%.2f <= $0.50, алерт не отправлен",
                cid, cname, cost_current,
            )
            # ROI-запись уже сохранена выше, просто пропускаем алерт
            continue

        # --- Проверка порога срабатывания ---
        # Порог строгий: -30.0% не срабатывает, -30.01% срабатывает
        if drop_pct <= -threshold:
            alert = {
                "campaign_id": cid,
                "campaign_name": cname,
                "roi_prev": roi_prev,
                "roi_current": roi_current,
                "drop_pct": drop_pct,
                "cost_current": cost_current,
                "revenue_current": revenue_current,
                "impressions": curr_data["impressions"],
                "clicks": curr_data["clicks"],
                "prev_hour": prev_hour,
                "prev_date": prev_date,
                "curr_hour": current_hour,
                "curr_date": current_date,
            }
            alerts.append(alert)
            logger.warning(
                "Алерт: кампания %d (%s) — падение ROI на %.2f%% "
                "(порог: %.1f%%)",
                cid, cname, drop_pct, threshold,
            )

    return alerts, roi_records


def _make_roi_record(
    campaign_id: int,
    campaign_name: str,
    hour_utc: int,
    date_utc: str,
    cost: float,
    revenue: float,
    impressions: int,
    clicks: int,
    roi_value: float,
) -> Dict[str, Any]:
    """
    Вспомогательная функция для создания записи roi_records.

    Возвращает словарь с единообразной структурой.
    """
    return {
        "campaign_id": campaign_id,
        "campaign_name": campaign_name,
        "hour_utc": hour_utc,
        "date_utc": date_utc,
        "cost": cost,
        "revenue": revenue,
        "impressions": impressions,
        "clicks": clicks,
        "roi_value": roi_value,
    }
