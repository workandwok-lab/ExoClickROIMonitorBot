"""
Загрузка конфигурации приложения из переменных окружения.

Поддерживает:
- Чтение .env файла через python-dotenv
- Валидацию обязательных полей
- Значения по умолчанию для опциональных параметров
- Парсинг списка chat_id (через запятую)
"""

import os
from dataclasses import dataclass, field
from typing import List

from dotenv import load_dotenv


@dataclass
class Config:
    """Конфигурация приложения — неизменяемый объект после загрузки."""

    # --- ExoClick API ---
    # Постоянный API Token из личного кабинета ExoClick
    exoclick_api_token: str

    # --- Telegram ---
    # Токен Telegram-бота (получен у @BotFather)
    telegram_bot_token: str

    # --- ExoClick API (опционально) ---
    # Базовый URL для ExoClick API v2
    exoclick_api_base_url: str = "https://api.exoclick.com/v2"

    # --- Telegram (опционально) ---
    # Список ID чатов для отправки алертов
    telegram_chat_ids: List[int] = field(default_factory=list)

    # --- Пороги и интервалы ---
    # Порог падения ROI в процентах (по умолчанию 30%)
    roi_drop_threshold: float = 30.0
    # Интервал между циклами проверки в минутах
    check_interval_minutes: int = 60

    # --- База данных ---
    # Путь к файлу SQLite
    db_path: str = "./roi_bot.db"

    # --- Логирование ---
    # Уровень логирования (INFO, DEBUG, ERROR)
    log_level: str = "INFO"
    # Путь к файлу лога
    log_file: str = "./roi_bot.log"

    # --- Таймзона ---
    timezone: str = "UTC"


def load_config(env_file: str = ".env") -> Config:
    """
    Загружает и валидирует конфигурацию из .env файла.

    Параметры:
        env_file: путь к .env файлу (по умолчанию .env в корне проекта)

    Возвращает:
        Config — объект с загруженными параметрами

    Исключения:
        ValueError: если не указаны обязательные переменные
    """
    # Загружаем переменные из .env файла (не перезаписывает системные переменные)
    load_dotenv(env_file, override=True)

    # --- Обязательные поля ---
    exoclick_api_token = os.getenv("EXOCLICK_API_TOKEN", "")
    telegram_bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "")
    telegram_chat_ids_str = os.getenv("TELEGRAM_CHAT_ID", "")

    # Валидация
    errors = []
    if not exoclick_api_token:
        errors.append("EXOCLICK_API_TOKEN не установлен")
    if not telegram_bot_token:
        errors.append("TELEGRAM_BOT_TOKEN не установлен")
    if not telegram_chat_ids_str:
        errors.append("TELEGRAM_CHAT_ID не установлен")

    if errors:
        raise ValueError(
            "Обязательные переменные окружения не заданы:\n  - " +
            "\n  - ".join(errors)
        )

    # Парсим chat_ids — может быть несколько через запятую
    try:
        telegram_chat_ids = [
            int(chat_id.strip())
            for chat_id in telegram_chat_ids_str.split(",")
            if chat_id.strip()
        ]
    except ValueError as e:
        raise ValueError(
            f"TELEGRAM_CHAT_ID содержит некорректное значение: {e}"
        )

    if not telegram_chat_ids:
        raise ValueError("TELEGRAM_CHAT_ID не содержит ни одного валидного ID чата")

    # --- Опциональные поля с значениями по умолчанию ---
    return Config(
        exoclick_api_token=exoclick_api_token,
        telegram_bot_token=telegram_bot_token,
        telegram_chat_ids=telegram_chat_ids,
        roi_drop_threshold=float(os.getenv("ROI_DROP_THRESHOLD", "30")),
        check_interval_minutes=int(os.getenv("CHECK_INTERVAL_MINUTES", "60")),
        db_path=os.getenv("DB_PATH", "./roi_bot.db"),
        log_level=os.getenv("LOG_LEVEL", "INFO"),
        log_file=os.getenv("LOG_FILE", "./roi_bot.log"),
        timezone=os.getenv("TIMEZONE", "UTC"),
        exoclick_api_base_url=os.getenv(
            "EXOCLICK_API_BASE_URL", "https://api.exoclick.com/v2"
        ),
    )
