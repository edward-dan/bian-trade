"""日志模块：支持控制台输出和文件日志轮转。

通过环境变量控制日志行为：
- LOG_LEVEL: 日志级别（默认 INFO）
- LOG_DIR: 日志文件目录（默认 ./logs）
- LOG_FILE: 日志文件名（默认 app.log）
- LOG_ROTATE_ENABLED: 是否启用日志轮转（默认 true）
- LOG_MAX_BYTES: 单文件最大字节数（默认 10MB）
- LOG_BACKUP_COUNT: 保留备份文件数（默认 7）
"""

from __future__ import annotations

import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

from utils.config_loader import get_bool_env, get_env, get_int_env, load_project_env


_LOG_FORMAT = "%(asctime)s | %(levelname)s | %(name)s | %(message)s"
_file_handler_initialized = False


def get_logger(name: str) -> logging.Logger:
    """获取日志记录器。

    如果记录器尚未配置 handler，则根据环境变量设置控制台输出。

    Args:
        name: 日志记录器名称。

    Returns:
        配置好的 Logger 实例。
    """
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger

    load_project_env()
    level_name = str(get_env("LOG_LEVEL", "INFO")).upper()
    level = getattr(logging, level_name, logging.INFO)
    logger.setLevel(level)

    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter(_LOG_FORMAT))
    logger.addHandler(handler)
    return logger


def setup_file_logging() -> str | None:
    """初始化文件日志输出。

    根据环境变量配置，在 root logger 上添加文件 handler。
    支持日志轮转（RotatingFileHandler），当文件达到 LOG_MAX_BYTES 时
    自动轮转，最多保留 LOG_BACKUP_COUNT 个备份。

    Returns:
        日志文件的绝对路径，如果未配置则返回 None。
    """
    global _file_handler_initialized
    if _file_handler_initialized:
        return None

    load_project_env()

    log_dir = str(get_env("LOG_DIR", "./logs")).strip()
    log_file = str(get_env("LOG_FILE", "app.log")).strip()
    rotate_enabled = get_bool_env("LOG_ROTATE_ENABLED", True)
    max_bytes = get_int_env("LOG_MAX_BYTES", 10485760)  # 10MB
    backup_count = get_int_env("LOG_BACKUP_COUNT", 7)
    level_name = str(get_env("LOG_LEVEL", "INFO")).upper()
    level = getattr(logging, level_name, logging.INFO)

    if not log_dir or not log_file:
        return None

    log_path = Path(log_dir)
    log_path.mkdir(parents=True, exist_ok=True)
    full_path = log_path / log_file

    root_logger = logging.getLogger()

    if rotate_enabled and max_bytes > 0:
        file_handler = RotatingFileHandler(
            filename=str(full_path),
            maxBytes=max_bytes,
            backupCount=backup_count,
            encoding="utf-8",
        )
    else:
        file_handler = logging.FileHandler(
            filename=str(full_path),
            encoding="utf-8",
        )

    file_handler.setLevel(level)
    file_handler.setFormatter(logging.Formatter(_LOG_FORMAT))
    root_logger.addHandler(file_handler)

    # 确保 root logger 级别不高于文件 handler 级别
    if root_logger.level == logging.WARNING or root_logger.level > level:
        root_logger.setLevel(level)

    _file_handler_initialized = True

    logging.getLogger("logger").info(
        "File logging initialized | path=%s rotate=%s max_bytes=%s backup_count=%s",
        full_path,
        rotate_enabled,
        max_bytes,
        backup_count,
    )
    return str(full_path.resolve())
