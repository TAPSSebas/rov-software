"""Logging: console + rotating file in ``system.log_dir``."""

from __future__ import annotations

import logging
import logging.handlers
from pathlib import Path

from rov.config import PROJECT_ROOT, SystemConfig

FORMAT = "%(asctime)s %(levelname)-7s %(name)-18s %(message)s"


def setup_logging(cfg: SystemConfig) -> Path:
    log_dir = Path(cfg.log_dir)
    if not log_dir.is_absolute():
        log_dir = PROJECT_ROOT / log_dir
    log_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    root.setLevel(cfg.log_level.upper())
    for h in list(root.handlers):
        root.removeHandler(h)
    console = logging.StreamHandler()
    console.setFormatter(logging.Formatter(FORMAT, "%H:%M:%S"))
    root.addHandler(console)
    fileh = logging.handlers.RotatingFileHandler(
        log_dir / "rov.log", maxBytes=5_000_000, backupCount=5, encoding="utf-8"
    )
    fileh.setFormatter(logging.Formatter(FORMAT))
    root.addHandler(fileh)
    # uvicorn access logs are noisy at 10 Hz polling
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    return log_dir
