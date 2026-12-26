"""Registro di Qube: ~/.local/share/qube/qube.log (max ~1 MB, più una copia precedente)."""
import logging
from logging.handlers import RotatingFileHandler

from library import data_dir

LOG_FILE = data_dir() / "qube.log"
_log = logging.getLogger("qube")


def setup() -> None:
    if _log.handlers:
        return
    try:
        h = RotatingFileHandler(LOG_FILE, maxBytes=1_000_000, backupCount=1, encoding="utf-8")
    except OSError:
        return
    h.setFormatter(logging.Formatter("%(asctime)s  %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S"))
    _log.addHandler(h)
    _log.setLevel(logging.INFO)


def info(msg: str, *args) -> None:
    setup()
    _log.info(msg, *args)


def warning(msg: str, *args) -> None:
    setup()
    _log.warning(msg, *args)


def error(msg: str, *args) -> None:
    setup()
    _log.error(msg, *args)
