"""Loguru-based logging setup for the application and its agents."""

from __future__ import annotations

import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from loguru import logger

from plm_commander.config import settings

_configured = False


def _installed_version(package: str) -> str:
    try:
        return version(package)
    except PackageNotFoundError:
        return "not installed"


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
    logger.info(
        "Runtime versions: Python {} | tokenizers {} | ChromaDB {} | ONNX Runtime {}",
        sys.version.split()[0],
        _installed_version("tokenizers"),
        _installed_version("chromadb"),
        _installed_version("onnxruntime"),
    )
    _configured = True