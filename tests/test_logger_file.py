from __future__ import annotations

import logging
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest


class TestSetupFileLogging:
    """测试文件日志初始化。"""

    def test_creates_log_file(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        """验证日志文件创建。"""
        log_dir = str(tmp_path / "test_logs")
        monkeypatch.setenv("LOG_DIR", log_dir)
        monkeypatch.setenv("LOG_FILE", "test.log")
        monkeypatch.setenv("LOG_ROTATE_ENABLED", "true")
        monkeypatch.setenv("LOG_MAX_BYTES", "1048576")
        monkeypatch.setenv("LOG_BACKUP_COUNT", "3")

        # 重置全局状态以允许重新初始化
        import utils.logger as logger_module
        monkeypatch.setattr(logger_module, "_file_handler_initialized", False)

        from utils.logger import setup_file_logging
        result = setup_file_logging()

        assert result is not None
        assert "test.log" in result
        assert Path(log_dir).exists()

    def test_returns_none_when_already_initialized(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """重复初始化返回 None。"""
        import utils.logger as logger_module
        monkeypatch.setattr(logger_module, "_file_handler_initialized", True)

        from utils.logger import setup_file_logging
        result = setup_file_logging()
        assert result is None

    def test_returns_none_when_no_log_dir(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """未配置 LOG_DIR 时返回 None。"""
        import utils.logger as logger_module
        monkeypatch.setattr(logger_module, "_file_handler_initialized", False)
        monkeypatch.setenv("LOG_DIR", "")
        monkeypatch.setenv("LOG_FILE", "app.log")

        from utils.logger import setup_file_logging
        result = setup_file_logging()
        assert result is None

    def test_writes_log_to_file(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        """验证日志实际写入文件。"""
        log_dir = str(tmp_path / "write_test_logs")
        monkeypatch.setenv("LOG_DIR", log_dir)
        monkeypatch.setenv("LOG_FILE", "write_test.log")
        monkeypatch.setenv("LOG_ROTATE_ENABLED", "false")

        import utils.logger as logger_module
        monkeypatch.setattr(logger_module, "_file_handler_initialized", False)

        from utils.logger import setup_file_logging
        log_path = setup_file_logging()
        assert log_path is not None

        test_logger = logging.getLogger("test_file_write")
        test_logger.setLevel(logging.INFO)
        test_logger.info("Test log message for file output")

        # 刷新所有 handler
        for handler in logging.getLogger().handlers:
            handler.flush()

        log_content = Path(log_path).read_text(encoding="utf-8")
        assert "File logging initialized" in log_content or len(log_content) > 0
