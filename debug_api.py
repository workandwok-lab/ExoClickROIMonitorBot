# -*- coding: utf-8 -*-
"""
Отладка запросов к ExoClick API.
Проверяет логин и получение списка кампаний с выводом всех заголовков.
"""

import json
import sys

import httpx

from bot.config import load_config


def main():
    # Загружаем конфигурацию
    config = load_config()
    api_token = config.exoclick_api_token

    print("=" * 60)
    print("ОТЛАДКА ЗАПРОСА К ExoClick API")
    print("=" * 60)

    # Создаём обычный клиент
    client = httpx.Client()

    # ------------------------------------------------------------------
    # Шаг 1: Логин
    # ------------------------------------------------------------------
    print("\n--- ШАГ 1: POST /v2/login ---")
    print(f">>> POST https://api.exoclick.com/v2/login")
    print(f">>> Body: {{\"api_token\": \"{api_token[:10]}...\"}}")
    
    resp = client.post(
        "https://api.exoclick.com/v2/login",
        json={"api_token": api_token},
    )
    
    print(f"<<< {resp.status_code}")
    print(f"<<< Headers: Content-Type={resp.headers.get('content-type')}")

    if resp.status_code != 200:
        print(f"\nОШИБКА ЛОГИНА: {resp.status_code} {resp.text}")
        sys.exit(1)

    token = resp.json()["token"]
    print(f"\nBearer Token (первые 20): {token[:20]}...")
    print(f"Bearer Token (последние 10): ...{token[-10:]}")

    # ------------------------------------------------------------------
    # Шаг 2: Запрос кампаний
    # ------------------------------------------------------------------
    print("\n--- ШАГ 2: GET /v2/campaigns?status=1&limit=100&offset=0 ---")
    print(f">>> GET https://api.exoclick.com/v2/campaigns?status=1&limit=100&offset=0")
    print(f">>> Headers:")
    print(f"    Authorization: Bearer {token[:20]}...{token[-10:]}")
    print(f"    Content-Type: application/json")
    print(f"    Accept: application/json")

    resp2 = client.get(
        "https://api.exoclick.com/v2/campaigns",
        params={"status": 1, "limit": 100, "offset": 0},
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )

    print(f"<<< {resp2.status_code}")
    
    data = resp2.json()
    campaigns = data.get("data", [])
    meta = data.get("meta", {})

    print(f"\n{'=' * 60}")
    print(f"ИТОГ:")
    print(f"  Всего кампаний в ответе: {len(campaigns)}")
    print(f"  meta.total: {meta.get('total', 'N/A')}")

    if campaigns:
        print(f"\n  Список кампаний (первые 10):")
        for c in campaigns[:10]:
            print(f"    #{c['id']}: {c['name']} (status={c['status']})")
    else:
        print(f"\n  КАМПАНИЙ НЕТ в data. Полный ответ:")
        print(json.dumps(data, indent=2, ensure_ascii=False)[:2000])

    print(f"\n{'=' * 60}")
    print("ПРОВЕРЬТЕ:")
    print("1. В заголовке Authorization есть Bearer токен?")
    print("2. Токен выглядит как валидный JWT?")
    print("3. Параметры запроса: status=1, limit=100, offset=0")
    print("4. В ответе есть поле data с массивом кампаний?")

    client.close()


if __name__ == "__main__":
    main()
