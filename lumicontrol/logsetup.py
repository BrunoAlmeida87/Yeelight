"""Configuração de logs: arquivo rotativo + buffer em memória para a interface."""

from __future__ import annotations

import collections
import logging
import logging.handlers
from pathlib import Path


class MemoryLogHandler(logging.Handler):
    def __init__(self, capacity: int = 2000):
        super().__init__()
        self.records: collections.deque[dict] = collections.deque(maxlen=capacity)
        self._seq = 0

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self._seq += 1
            self.records.append({
                "seq": self._seq,
                "ts": record.created,
                "level": record.levelname,
                "logger": record.name,
                "message": record.getMessage() + (("\n" + self.formatter.formatException(record.exc_info))
                                                  if record.exc_info and self.formatter else ""),
            })
        except Exception:  # noqa: BLE001
            self.handleError(record)

    def tail(self, limit: int = 500, level: str | None = None, after: int = 0) -> list[dict]:
        levels = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
        min_idx = levels.index(level) if level in levels else 0
        items = [r for r in self.records if r["seq"] > after and levels.index(r["level"]) >= min_idx]
        return items[-limit:]


memory_handler = MemoryLogHandler()
_configured = False


def setup_logging(level: str = "INFO", logs_dir: Path | None = None) -> None:
    global _configured
    root = logging.getLogger()
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S")
    if not _configured:
        console = logging.StreamHandler()
        console.setFormatter(fmt)
        root.addHandler(console)
        memory_handler.setFormatter(fmt)
        root.addHandler(memory_handler)
        if logs_dir is not None:
            logs_dir.mkdir(parents=True, exist_ok=True)
            fh = logging.handlers.RotatingFileHandler(logs_dir / "lumicontrol.log", maxBytes=2_000_000, backupCount=5,
                                                      encoding="utf-8")
            fh.setFormatter(fmt)
            root.addHandler(fh)
        _configured = True
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    memory_handler.setLevel(logging.DEBUG)
    for noisy in ("uvicorn.access", "websockets", "asyncio"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
