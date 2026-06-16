# -*- coding: utf-8 -*-
"""
Отладка запросов статистики к ExoClick API.
Пробует разные варианты эндпоинтов и форматов.
"""

import json
import sys
import httpx
from bot.config import load_config

BASE = "https://api.exoclick.com/v2"


def try_endpoint(client, token, method, path, payload, label):
    """Пробует отправить запрос и выводит результат."""
    url = f"{BASE}{path}"
    print(f"\n{'='*60}")
    print(f"Пробуем: {method} {path}")
    print(f"  {label}")
    print(f"  Payload: {json.dumps(payload, indent=4)}")
    try:
        if method == "POST":
            resp = client.post(url, json=payload, headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            })
        else:
            resp = client.get(url, params=payload, headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            })
        print(f"  -> HTTP {resp.status_code}")
        try:
            data = resp.json()
            body = json.dumps(data, indent=2, ensure_ascii=False)
            if len(body) > 800:
                body = body[:800] + "\n  ... (truncated)"
            print(f"  -> Response: {body}")
        except:
            print(f"  -> Response: {resp.text[:500]}")
        if resp.status_code == 200:
            return resp.json()
    except Exception as e:
        print(f"  -> ERROR: {e}")
    return None


def main():
    config = load_config()
    api_token = config.exoclick_api_token
    client = httpx.Client(timeout=30)

    # --- Логин ---
    print("Логин...")
    resp = client.post(f"{BASE}/login", json={"api_token": api_token})
    if resp.status_code != 200:
        print(f"Ошибка логина: {resp.status_code} {resp.text}")
        return
    token = resp.json()["token"]
    print(f"Bearer token получен: {token[:20]}...{token[-10:]}")
    print()

    # Получаем ID кампаний для фильтра
    resp_c = client.get(
        f"{BASE}/campaigns",
        params={"status": 1, "limit": 5, "offset": 0},
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        },
    )
    campaigns = list(resp_c.json().get("result", {}).values())
    campaign_ids = [c["id"] for c in campaigns[:3]]
    print(f"ID кампаний для теста: {campaign_ids}")
    print()

    # === Вариант 1: POST /statistics/a/campaign (как в ТЗ) ===
    try_endpoint(client, token, "POST", "/statistics/a/campaign", {
        "group_by": ["campaign_id", "hour"],
        "filter": {
            "date_from": "2026-05-28",
            "date_to": "2026-05-28",
            "hour": [8],
            "campaign_id": campaign_ids,
        },
        "projection": {
            "base": ["campaign_id", "cost", "revenue", "impressions", "clicks"]
        },
        "totals": 0,
        "timezone": "UTC",
    }, "projection как объект, эндпоинт /a/campaign")

    # === Вариант 2: POST /statistics/a (без /campaign) ===
    try_endpoint(client, token, "POST", "/statistics/a", {
        "group_by": ["campaign_id", "hour"],
        "filter": {
            "date_from": "2026-05-28",
            "date_to": "2026-05-28",
            "hour": [8],
            "campaign_id": campaign_ids,
        },
        "projection": {
            "base": ["campaign_id", "cost", "revenue", "impressions", "clicks"]
        },
        "totals": 0,
        "timezone": "UTC",
    }, "projection как объект, эндпоинт /a")

    # === Вариант 3: POST /statistics/a/campaign (projection как массив, без campaign_id в projection) ===
    try_endpoint(client, token, "POST", "/statistics/a/campaign", {
        "group_by": ["campaign_id", "hour"],
        "filter": {
            "date_from": "2026-05-28",
            "date_to": "2026-05-28",
            "hour": [8],
            "campaign_id": campaign_ids,
        },
        "projection": {
            "base": ["*"]
        },
        "totals": 0,
        "timezone": "UTC",
    }, "projection base:*")

    # === Вариант 4: GET /statistics/a/campaign ===
    try_endpoint(client, token, "GET", "/statistics/a/campaign", {
        "group_by[]": ["campaign_id", "hour"],
        "filter[date_from]": "2026-05-28",
        "filter[date_to]": "2026-05-28",
        "filter[hour][]": 8,
        "totals": 0,
    }, "GET запрос с query params")

    client.close()


if __name__ == "__main__":
    main()
