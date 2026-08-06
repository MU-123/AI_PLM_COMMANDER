"""Loguru-based logging setup for the application and its agents."""

from __future__ import annotations

import sys
from pathlib import Path

from loguru import logger

from plm_commander.config import settings

_configured = False


def configure_logging(level: str | None = None, log_file: Path | None = None) -> None:
    """Idempotent logger configuration."""
    global _configured
    if _configured:
        return

    level = (level or settings.log_level).upper()
    sink = "logs/plm_commander.log"

    logger.remove()
    logger.add(
        sink,
        level=level,
        rotation="5 MB",
        retention="7 days",
        backtrace=True,
        diagnose=False,
        encoding="utf-8",
    )
    logger.add(
        sys.stderr,
        level=level,
        colorize=True,
        enqueue=True,
        backtrace=False,
        diagnose=False,
    )
    _configured = True