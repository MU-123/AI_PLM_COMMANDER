"""PLM Commander - AI Copilot for the PLM Support Team."""

from plm_commander.config import settings
from plm_commander.logging_setup import configure_logging

__version__ = "0.1.0"

configure_logging()

__all__ = ["settings", "configure_logging", "__version__"]