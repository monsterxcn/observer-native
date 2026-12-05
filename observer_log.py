"""One rolling log file for the failures an operator has to report.

The program used to write only the discovery trace, so a failed capture, an
FTP login that never succeeded or a dialog that raised inside a signal handler
left no trace at all — the only evidence was the sentence the operator
remembered. Everything that can fail now goes through this module:

    ~/.config/observer-native/observer.log

The file is rotated at 1 MB with two old copies, and every record carries the
time, the level and a short component tag. Worker threads call
``exception()`` from their ``except`` block, which stores the full traceback.

Nothing in here touches GTK, so it can be imported from the protocol modules
(``observer_ftp``/``observer_scope``) as well.
"""

import logging
import logging.handlers
import os
from pathlib import Path
import sys
import traceback

LOGGER_NAME = "observer"
MAX_BYTES = 1024 * 1024
BACKUPS = 2

_LOG = logging.getLogger(LOGGER_NAME)
_started = False


def log_path():
    """The same directory as settings.json, so one folder holds all state."""
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "observer-native" / "observer.log"


def setup(version="", root=None):
    """Install the file handler once; safe to call from any thread."""
    global _started
    if _started:
        return _LOG
    _started = True
    _LOG.setLevel(logging.DEBUG)
    _LOG.propagate = False
    path = log_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(
            str(path), maxBytes=MAX_BYTES, backupCount=BACKUPS, encoding="utf-8")
    except OSError:
        # A read-only home must not stop the program from starting.
        handler = logging.NullHandler()
    handler.setFormatter(logging.Formatter(
        "%(asctime)s %(levelname)-7s %(message)s", "%Y-%m-%d %H:%M:%S"))
    _LOG.addHandler(handler)
    _LOG.info("启动 Observer %s · 定义目录 %s · Python %s",
              version or "?", root or "?", sys.version.split()[0])
    return _LOG


def _message(tag, text):
    return "[{}] {}".format(tag, text) if tag else text


def info(text, tag="ui"):
    setup()
    _LOG.info(_message(tag, text))


def warning(text, tag="ui"):
    setup()
    _LOG.warning(_message(tag, text))


def error(text, tag="ui", exc_info=False):
    setup()
    _LOG.error(_message(tag, text), exc_info=exc_info)


def exception(text, tag="ui"):
    """Log the exception currently being handled, with its traceback."""
    setup()
    _LOG.error("[%s] %s\n%s", tag, text, traceback.format_exc())


def log_search(trace, error=None, devices=()):
    """The discovery round, kept in the same file as every other failure."""
    setup()
    lines = ["搜索变频器："]
    lines.extend("    " + line for line in (trace or []))
    if error:
        lines.append("    错误：{}".format(error))
    lines.append("    结果：{} 个设备".format(len(devices)))
    _LOG.info("\n".join(lines))
