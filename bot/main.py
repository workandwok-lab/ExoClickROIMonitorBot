"""
Точка входа в приложение ExoClick ROI Monitor Bot.

Запускает асинхронный планировщик APScheduler, который выполняет
проверку ROI всех активных кампаний строго в начале каждого часа (00 минут).

Первая проверка — в ближайший целый час после запуска (например,
запуск в 12:40 → первая проверка в 13:00), чтобы в БД уже были
данные за полный предыдущий час для корректного сравнения.

Поток данных:
1. Планировщик (CronTrigger, minute=0) запускает цикл проверки
2. ExoClickClient → POST /v2/login → Bearer Token
3. ExoClickClient → GET /v2/campaigns → список кампаний
4. ExoClickClient → GET /v2/statistics/a/campaign → статус за H
5. ExoClickClient → GET /v2/statistics/a/campaign → статус за H-1
6. roi_calculator → расчёт ROI и сравнение
7. При падении > порога → TelegramAlertSender → алерт
8. storage → сохранение ROI и алертов в БД

Логирование: TimedRotatingFileHandler с ротацией каждые 6 часов.
"""

import asyncio
import logging
import sys
from datetime import datetime, timezone, timedelta
from logging.handlers import TimedRotatingFileHandler

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from bot.config import load_config, Config
from bot.storage import Storage
from bot.exoclick_api import (
    ExoClickClient,
    ExoClickAPIError,
    ExoClickRateLimitError,
)
from bot.roi_calculator import process_campaigns
from bot.telegram_alerts import TelegramAlertSender
from bot.telegram_handler import TelegramMessageHandler

logger = logging.getLogger("roi_bot")


# =============================================================================
# Настройка логирования
# =============================================================================


def setup_logging(config: Config):
    """
    Настройка логирования приложения.

    - Вывод в консоль (stdout)
    - Запись в файл с ротацией (max 10 MB, 5 бэкапов)
    - Уровень логирования из конфигурации
    """
    log_format = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    log_level = getattr(logging, config.log_level.upper(), logging.INFO)

    # Настройка корневого логгера
    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)

    # Очищаем существующие обработчики, если они есть
    root_logger.handlers.clear()

    # Форматтер
    formatter = logging.Formatter(log_format)

    # Обработчик для файла с временной ротацией (каждые 6 часов)
    file_handler = TimedRotatingFileHandler(
        config.log_file,
        when="H",
        interval=6,
        backupCount=4,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    root_logger.addHandler(file_handler)

    # Обработчик для консоли
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)
    root_logger.addHandler(console_handler)

    logger.info(
        "Логирование настроено: уровень=%s, файл=%s",
        config.log_level, config.log_file,
    )


# =============================================================================
# Основной цикл проверки ROI
# =============================================================================


async def check_cycle(
    config: Config,
    storage: Storage,
    telegram: TelegramAlertSender,
):
    """
    Основной цикл проверки ROI всех активных кампаний.

    Выполняется по расписанию (каждый час).
    Содержит полную цепочку: аутентификация → получение кампаний →
    статистика → расчёт ROI → алерты → сохранение в БД.

    Параметры:
        config: конфигурация приложения
        storage: хранилище БД
        telegram: отправитель Telegram-алертов
    """
    cycle_start = datetime.now(timezone.utc)
    logger.info("=" * 50)
    logger.info("Начат цикл проверки ROI: %s", cycle_start.isoformat())

    try:
        async with ExoClickClient(
            config.exoclick_api_token,
            config.exoclick_api_base_url,
        ) as exoclick:

            # ---------------------------------------------------------------
            # Шаг 1-2: Получить список активных кампаний
            # ---------------------------------------------------------------
            campaigns = await exoclick.get_campaigns()

            if not campaigns:
                logger.warning("Нет активных кампаний, цикл завершён")
                return

            campaign_ids = [c["id"] for c in campaigns]

            # ---------------------------------------------------------------
            # Шаг 3: Определить текущий и предыдущий час (UTC)
            # ---------------------------------------------------------------
            now = datetime.now(timezone.utc)
            current_hour = now.hour
            current_date = now.strftime("%Y-%m-%d")

            prev_dt = now - timedelta(hours=1)
            prev_hour = prev_dt.hour
            prev_date = prev_dt.strftime("%Y-%m-%d")

            logger.info(
                "Текущий час: %s %02d:00 UTC | Предыдущий час: %s %02d:00 UTC",
                current_date, current_hour, prev_date, prev_hour,
            )

            # ---------------------------------------------------------------
            # Шаг 4-5: Получить статистику за текущий и предыдущий час
            # ---------------------------------------------------------------
            current_stats = await exoclick.get_statistics(
                current_date, current_hour, campaign_ids,
            )

            # Задержка между запросами статистики (rate limiting, см. ТЗ п. 9.2)
            await asyncio.sleep(1.5)

            prev_stats = await exoclick.get_statistics(
                prev_date, prev_hour, campaign_ids,
            )

            # ---------------------------------------------------------------
            # Шаг 6: Расчёт ROI и детекция падений
            # ---------------------------------------------------------------
            alerts, roi_records = await process_campaigns(
                campaigns=campaigns,
                current_stats=current_stats,
                prev_stats=prev_stats,
                current_hour=current_hour,
                current_date=current_date,
                prev_hour=prev_hour,
                prev_date=prev_date,
                storage=storage,
                threshold=config.roi_drop_threshold,
            )

            # ---------------------------------------------------------------
            # Шаг 7: Сохранить ROI-записи в БД
            # ---------------------------------------------------------------
            await storage.save_roi_records(roi_records)
            logger.info("Сохранено %d записей ROI в БД", len(roi_records))

            # ---------------------------------------------------------------
            # Шаг 8: Отправить алерты в Telegram и сохранить в лог
            # ---------------------------------------------------------------
            # Дедупликация отключена: каждый час при падении ROI > порога
            # и cost > $0.50 отправляется алерт, чтобы видеть динамику
            for alert in alerts:
                results = await telegram.send_alert(alert)

                # Определяем, успешно ли отправлено во все чаты
                all_sent = all(results.values())

                # Формируем сообщение об ошибке, если были неудачные отправки
                error_msg = None
                if not all_sent:
                    failed_chats = [
                        str(cid) for cid, ok in results.items() if not ok
                    ]
                    error_msg = (
                        f"Не удалось отправить в чаты: {', '.join(failed_chats)}"
                    )

                # Сохраняем алерт в БД
                await storage.save_alert({
                    "campaign_id": alert["campaign_id"],
                    "campaign_name": alert["campaign_name"],
                    "alert_time_utc": datetime.now(timezone.utc).isoformat(),
                    "roi_prev": alert["roi_prev"],
                    "roi_current": alert["roi_current"],
                    "drop_pct": alert["drop_pct"],
                    "telegram_sent": all_sent,
                    "error_message": error_msg,
                })

            # ---------------------------------------------------------------
            # Шаг 9: Очистка устаревших записей (alert_log > 90d, roi > 7d)
            # ---------------------------------------------------------------
            await storage.cleanup_old_records()

            # ---------------------------------------------------------------
            # Шаг 10: Сохранить состояние — время последнего успешного цикла
            # ---------------------------------------------------------------
            await storage.set_bot_state(
                "last_run_utc",
                datetime.now(timezone.utc).isoformat(),
            )

            logger.info(
                "Цикл проверки завершён успешно. "
                "Обработано кампаний: %d, алертов: %d",
                len(campaigns), len(alerts),
            )

    except ExoClickRateLimitError as e:
        logger.error("Rate limit превышен: %s. Цикл пропущен.", e)
    except ExoClickAPIError as e:
        logger.error("Ошибка ExoClick API: %s. Цикл пропущен.", e)
    except Exception as e:
        logger.exception(
            "Критическая ошибка в цикле проверки: %s", e
        )


# =============================================================================
# Главная функция
# =============================================================================


async def main():
    """
    Главная функция приложения.

    Последовательность действий:
    1. Загрузка конфигурации из .env
    2. Настройка логирования
    3. Инициализация БД (создание таблиц)
    4. Создание Telegram-отправителя
    5. Настройка и запуск планировщика APScheduler (CronTrigger, minute=0)
    6. Выполнение первого цикла проверки сразу при старте (warmup)
    7. Ожидание сигнала завершения
    """
    # Загрузка конфигурации
    try:
        config = load_config()
    except ValueError as e:
        print(f"Ошибка конфигурации: {e}", file=sys.stderr)
        sys.exit(1)

    # Настройка логирования
    setup_logging(config)

    logger.info("=" * 50)
    logger.info("Запуск ExoClick ROI Monitor Bot v1.0")
    logger.info("=" * 50)
    logger.info(
        "Параметры: интервал=%d мин, порог=%.1f%%, БД=%s",
        config.check_interval_minutes,
        config.roi_drop_threshold,
        config.db_path,
    )

    # Инициализация хранилища
    storage = Storage(config.db_path)
    await storage.init_db()

    # ------------------------------------------------------------------
    # Загрузка активных чатов из БД (подписчики, прошедшие /start)
    # Если в БД есть подписчики — используем их.
    # Если БД пуста — используем chat_id из .env как начальный список.
    # ------------------------------------------------------------------
    active_chat_ids = await storage.load_active_chat_ids()
    if not active_chat_ids:
        # Первый запуск: берём начальный список из .env
        active_chat_ids = list(config.telegram_chat_ids)
        logger.info(
            "В БД нет подписчиков. Использую chat_id из .env: %s",
            active_chat_ids,
        )
    else:
        logger.info(
            "Загружено %d активных подписчиков из БД: %s",
            len(active_chat_ids), active_chat_ids,
        )

    # Инициализация Telegram-отправителя c динамическим списком чатов
    telegram = TelegramAlertSender(
        config.telegram_bot_token,
        active_chat_ids,
    )

    # ------------------------------------------------------------------
    # Колбэк: при успешной авторизации через /start добавляем chat_id
    # в список получателей и сохраняем обновлённый список в БД.
    # ------------------------------------------------------------------
    async def on_user_authorized(chat_id: int):
        """Добавляет chat_id в список рассылки и сохраняет в БД."""
        telegram.add_chat_id(chat_id)
        await storage.save_active_chat_ids(telegram.chat_ids)
        logger.info(
            "Пользователь %s подписан на алерты. "
            "Всего подписчиков: %d",
            chat_id,
            len(telegram.chat_ids),
        )

    # Инициализация обработчика входящих сообщений (контроль доступа + /start)
    msg_handler = TelegramMessageHandler(
        config.telegram_bot_token,
        on_authorized=on_user_authorized,
        storage=storage,
    )

    # Создание и настройка планировщика
    scheduler = AsyncIOScheduler()

    # Добавление задачи по расписанию — строго каждый час в 00 минут
    scheduler.add_job(
        check_cycle,
        CronTrigger(minute=0),
        args=[config, storage, telegram],
        id="roi_check",
        name="Проверка ROI кампаний",
        misfire_grace_time=300,  # 5 минут на случай пропуска запуска
        replace_existing=True,
    )

    # Запуск планировщика
    scheduler.start()
    now = datetime.now(timezone.utc)
    next_run = now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    logger.info(
        "Планировщик запущен. Первая проверка: %s UTC, "
        "далее — каждый час в 00 минут",
        next_run.strftime("%Y-%m-%d %H:%M"),
    )

    # Первый цикл запускаем сразу при старте (warmup),
    # чтобы пользователь сразу увидел результат.
    # Последующие циклы — строго каждый час в 00 минут по CronTrigger.
    logger.info("Выполнение первого цикла проверки (startup warmup)...")
    await check_cycle(config, storage, telegram)

    # Запуск фоновой задачи для обработки входящих сообщений
    # (проверка авторизации, отказ неавторизованным пользователям)
    msg_handler_task = asyncio.create_task(msg_handler.run_forever())

    # Бесконечное ожидание с проверкой каждые 60 секунд
    try:
        while True:
            await asyncio.sleep(60)
    except KeyboardInterrupt:
        logger.info("Получен сигнал KeyboardInterrupt, останавливаюсь...")
    except asyncio.CancelledError:
        logger.info("Получен сигнал отмены, останавливаюсь...")
    finally:
        logger.info("Завершение работы...")
        scheduler.shutdown(wait=False)
        msg_handler.stop()
        msg_handler_task.cancel()
        await msg_handler.close()
        await storage.close()
        await telegram.close()
        logger.info("Приложение остановлено")


# =============================================================================
# Точка входа
# =============================================================================

if __name__ == "__main__":
    asyncio.run(main())
