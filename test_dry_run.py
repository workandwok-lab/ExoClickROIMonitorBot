# -*- coding: utf-8 -*-
"""
Тестовый dry-run прогон системы ExoClick ROI Monitor Bot.

Имитирует полный цикл проверки без обращения к реальному ExoClick API.
Проверяет:
- Инициализацию БД
- Расчёт ROI
- Детекцию падений
- Сохранение в БД
- Формирование и отправку Telegram-сообщения (если настроен .env)

Использование:
    python test_dry_run.py

Для отправки тестового алерта в Telegram:
    1. Скопируйте .env.example -> .env
    2. Заполните TELEGRAM_BOT_TOKEN и TELEGRAM_CHAT_ID
    3. Запустите скрипт
"""

import asyncio
import logging
import sys
from datetime import datetime, timezone, timedelta

# Настраиваем корневой логгер на вывод в консоль
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    stream=sys.stdout,
)
logger = logging.getLogger("test_dry_run")

# Подавляем лишние логи httpx, aiosqlite
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("aiosqlite").setLevel(logging.WARNING)

# Используем строковые заменители для Юникод-символов,
# чтобы избежать проблем с кодировкой консоли Windows
CHECK = "[OK]"
CROSS = "[FAIL]"
WARN = "[!]"
INFO_SIGN = "[i]"
ARROW = "->"


def pprint(message):
    """Вывод в консоль с принудительной cp1251."""
    try:
        print(message)
    except UnicodeEncodeError:
        print(message.encode("ascii", errors="replace").decode("ascii"))


async def run_dry_run():
    """Выполняет имитацию полного цикла проверки ROI."""
    pprint("=" * 60)
    pprint("  DRY-RUN: ExoClick ROI Monitor Bot - тестовый прогон")
    pprint("=" * 60)
    pprint("")

    # ------------------------------------------------------------------
    # 1. Пробуем загрузить .env для Telegram (если есть)
    # ------------------------------------------------------------------
    telegram_token = None
    telegram_chat_ids = []

    try:
        from bot.config import load_config
        config = load_config()
        telegram_token = config.telegram_bot_token
        telegram_chat_ids = config.telegram_chat_ids
        pprint(f"{CHECK} .env загружен")
        pprint(f"    Telegram чаты: {telegram_chat_ids}")
    except Exception as e:
        pprint(f"{WARN} .env не найден или неполный. Telegram-отправка будет пропущена.")
        pprint(f"    Причина: {e}")
        pprint("    Чтобы протестировать Telegram, создайте .env из .env.example")
        pprint("")
        telegram_token = None

    # ------------------------------------------------------------------
    # 2. Инициализация БД (в памяти)
    # ------------------------------------------------------------------
    from bot.storage import Storage

    storage = Storage(":memory:")
    await storage.init_db()
    pprint(f"{CHECK} SQLite инициализирована (в памяти)")

    # ------------------------------------------------------------------
    # 3. Создаём тестовые кампании
    # ------------------------------------------------------------------
    campaigns = [
        {"id": 1001, "name": "Test Campaign Alpha"},
        {"id": 1002, "name": "Test Campaign Beta"},
        {"id": 1003, "name": "Test Campaign Gamma (stable)"},
        {"id": 1004, "name": "Test Campaign Delta (new)"},
    ]
    pprint(f"{CHECK} Создано {len(campaigns)} тестовых кампаний")

    # ------------------------------------------------------------------
    # 4. Определяем часы для теста
    # ------------------------------------------------------------------
    now = datetime.now(timezone.utc)
    current_hour = now.hour
    current_date = now.strftime("%Y-%m-%d")

    prev_dt = now - timedelta(hours=1)
    prev_hour = prev_dt.hour
    prev_date = prev_dt.strftime("%Y-%m-%d")

    pprint(f"{CHECK} Текущий час: {current_date} {current_hour}:00 UTC")
    pprint(f"{CHECK} Предыдущий час: {prev_date} {prev_hour}:00 UTC")
    pprint("")

    # ------------------------------------------------------------------
    # 5. Генерируем тестовую статистику
    # ------------------------------------------------------------------
    # Campaign 1001: было ROI +50%, стало -10% -> падение -120% -> АЛЕРТ!
    # Campaign 1002: было ROI +5%, стало +8% -> рост -> без алерта
    # Campaign 1003: было ROI -20%, стало -10% -> улучшение -> без алерта
    # Campaign 1004: новая, есть только данные текущего часа

    prev_stats = [
        {
            "campaign_id": 1001,
            "cost": 100.0,
            "revenue": 150.0,
            "impressions": 5000,
            "clicks": 120,
        },
        {
            "campaign_id": 1002,
            "cost": 200.0,
            "revenue": 210.0,
            "impressions": 8000,
            "clicks": 200,
        },
        {
            "campaign_id": 1003,
            "cost": 50.0,
            "revenue": 40.0,
            "impressions": 3000,
            "clicks": 60,
        },
    ]

    current_stats = [
        {
            "campaign_id": 1001,
            "cost": 150.0,
            "revenue": 135.0,
            "impressions": 6000,
            "clicks": 90,
        },
        {
            "campaign_id": 1002,
            "cost": 200.0,
            "revenue": 216.0,
            "impressions": 7500,
            "clicks": 195,
        },
        {
            "campaign_id": 1003,
            "cost": 50.0,
            "revenue": 45.0,
            "impressions": 3200,
            "clicks": 65,
        },
        {
            "campaign_id": 1004,
            "cost": 10.0,
            "revenue": 12.0,
            "impressions": 500,
            "clicks": 15,
        },
    ]

    pprint("[*] Статистика предыдущего часа (H-1):")
    pprint("    Campaign 1001: cost=$100, revenue=$150  -> ROI=+50.00%")
    pprint("    Campaign 1002: cost=$200, revenue=$210  -> ROI=+5.00%")
    pprint("    Campaign 1003: cost=$50,  revenue=$40   -> ROI=-20.00%")
    pprint("    Campaign 1004: (нет данных - новая кампания)")
    pprint("")

    pprint("[*] Статистика текущего часа (H):")
    pprint("    Campaign 1001: cost=$150, revenue=$135  -> ROI=-10.00%")
    pprint("    Campaign 1002: cost=$200, revenue=$216  -> ROI=+8.00%")
    pprint("    Campaign 1003: cost=$50,  revenue=$45   -> ROI=-10.00%")
    pprint("    Campaign 1004: cost=$10,  revenue=$12   -> ROI=+20.00%")
    pprint("")

    # ------------------------------------------------------------------
    # 6. Запускаем process_campaigns
    # ------------------------------------------------------------------
    from bot.roi_calculator import process_campaigns

    pprint("[*] Запуск process_campaigns...")
    alerts, roi_records = await process_campaigns(
        campaigns=campaigns,
        current_stats=current_stats,
        prev_stats=prev_stats,
        current_hour=current_hour,
        current_date=current_date,
        prev_hour=prev_hour,
        prev_date=prev_date,
        storage=storage,
        threshold=30.0,
    )
    pprint("")

    # ------------------------------------------------------------------
    # 7. Результаты
    # ------------------------------------------------------------------
    pprint("=" * 60)
    pprint("  РЕЗУЛЬТАТЫ")
    pprint("=" * 60)

    pprint(f"\n[ROI Records] Сохранено: {len(roi_records)}")
    for rec in roi_records:
        pprint(f"  Кампания {rec['campaign_id']} ({rec['campaign_name']}): "
               f"ROI={rec['roi_value']:+.2f}%")

    pprint(f"\n[Alerts] Обнаружено: {len(alerts)}")
    if alerts:
        for a in alerts:
            pprint(f"  *** АЛЕРТ: Кампания {a['campaign_id']} ({a['campaign_name']})")
            pprint(f"      ROI {a['roi_prev']:+.2f}% -> {a['roi_current']:+.2f}%")
            pprint(f"      Падение: {a['drop_pct']:.1f}%")
            pprint(f"      Расходы: ${a['cost_current']:.2f}, "
                   f"Доход: ${a['revenue_current']:.2f}")
    else:
        pprint("  (нет алертов)")

    # ------------------------------------------------------------------
    # 7. Сохранить ROI-записи в БД
    # ------------------------------------------------------------------
    await storage.save_roi_records(roi_records)
    pprint(f"{CHECK} ROI-записи сохранены в БД")

    # ------------------------------------------------------------------
    # 8. Отправка тестового алерта в Telegram (если настроен)
    # ------------------------------------------------------------------
    pprint("")
    pprint("=" * 60)
    pprint("  TELEGRAM")
    pprint("=" * 60)

    if telegram_token and telegram_chat_ids:
        from bot.telegram_alerts import TelegramAlertSender

        pprint(f"[*] Отправляю алерт в Telegram...")
        telegram = TelegramAlertSender(telegram_token, telegram_chat_ids)

        if alerts:
            for alert in alerts:
                results = await telegram.send_alert(alert)
                for chat_id, ok in results.items():
                    status = CHECK if ok else CROSS
                    pprint(f"  [{status}] Чат {chat_id}: "
                           f"{'отправлено' if ok else 'ОШИБКА'}")
        else:
            # Если алертов не было - отправляем тестовое сообщение
            test_alert = {
                "campaign_id": 9999,
                "campaign_name": "TEST DRY RUN",
                "drop_pct": -45.3,
                "prev_hour": prev_hour,
                "roi_prev": 50.0,
                "curr_hour": current_hour,
                "roi_current": -10.0,
                "cost_current": 150.0,
                "revenue_current": 135.0,
                "impressions": 6000,
                "clicks": 90,
            }
            results = await telegram.send_alert(test_alert)
            for chat_id, ok in results.items():
                status = CHECK if ok else CROSS
                pprint(f"  [{status}] Чат {chat_id}: "
                       f"{'тестовое сообщение отправлено' if ok else 'ОШИБКА'}")

        await telegram.close()
    else:
        pprint(f"{WARN} Telegram не настроен. Пропускаю отправку.")
        pprint("    Чтобы протестировать, создайте .env из .env.example")
        pprint("    и заполните TELEGRAM_BOT_TOKEN и TELEGRAM_CHAT_ID")

    # ------------------------------------------------------------------
    # 9. Итог
    # ------------------------------------------------------------------
    pprint("")
    pprint("=" * 60)
    pprint("  ИТОГ ТЕСТА")
    pprint("=" * 60)

    all_ok = True

    # Проверяем, что алерт для 1001 сработал
    alert_ids = [a["campaign_id"] for a in alerts]
    if 1001 in alert_ids:
        pprint(f"{CHECK} Campaign 1001: падение обнаружено корректно")
    else:
        pprint(f"{CROSS} Campaign 1001: падение НЕ обнаружено (ошибка!)")
        all_ok = False

    # Проверяем, что для 1002, 1003, 1004 алертов нет
    for cid in [1002, 1003, 1004]:
        if cid not in alert_ids:
            pprint(f"{CHECK} Campaign {cid}: корректно не сработала")
        else:
            pprint(f"{CROSS} Campaign {cid}: ложное срабатывание (ошибка!)")
            all_ok = False

    # Проверяем, что ROI-записей 4
    if len(roi_records) == 4:
        pprint(f"{CHECK} Все 4 кампании сохранены в ROI history")
    else:
        pprint(f"{CROSS} Ожидалось 4 ROI записи, получено {len(roi_records)}")
        all_ok = False

    # Проверяем запись в БД
    saved = await storage.get_last_roi(1001)
    if saved and saved["roi_value"] == -10.0:
        pprint(f"{CHECK} БД: ROI для кампании 1001 сохранён корректно")
    else:
        pprint(f"{CROSS} БД: проблема с сохранением ROI для 1001: {saved}")
        all_ok = False

    # Проверяем bot_state
    await storage.set_bot_state("last_run_utc", datetime.now(timezone.utc).isoformat())
    state_val = await storage.get_bot_state("last_run_utc")
    if state_val:
        pprint(f"{CHECK} БД: bot_state сохранён корректно")
    else:
        pprint(f"{CROSS} БД: bot_state не сохранился")

    await storage.close()

    pprint("")
    if all_ok:
        pprint("  *** DRY-RUN ЗАВЕРШЁН: ВСЕ ПРОВЕРКИ ПРОЙДЕНЫ ***")
    else:
        pprint("  *** DRY-RUN ЗАВЕРШЁН: ЕСТЬ ОШИБКИ ***")
    pprint("=" * 60)


if __name__ == "__main__":
    asyncio.run(run_dry_run())
