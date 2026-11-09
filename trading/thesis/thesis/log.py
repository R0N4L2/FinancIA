"""Logging estructurado (una línea JSON por evento) con el id de traza, sin secretos."""
import json
import logging
import re
import sys

from opentelemetry import trace

_SECRET = re.compile(r"sk-ant-[A-Za-z0-9_\-]+")
_STD = set(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {"message", "asctime"}


def _clean(value):
    return _SECRET.sub("[clave oculta]", value) if isinstance(value, str) else value


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        line = {"ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"), "level": record.levelname,
                "logger": record.name, "msg": _clean(record.getMessage())}
        ctx = trace.get_current_span().get_span_context()
        if ctx.is_valid:
            line["trace_id"] = format(ctx.trace_id, "032x")
        line.update({k: _clean(v) for k, v in vars(record).items() if k not in _STD})
        if record.exc_info:
            line["exc"] = _clean(self.formatException(record.exc_info))
        return json.dumps(line, ensure_ascii=False, default=str)


def get_logger(name: str) -> logging.Logger:
    root = logging.getLogger("thesis")
    if not root.handlers:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(JsonFormatter())
        root.addHandler(handler)
        root.setLevel(logging.INFO)
        root.propagate = False
    return logging.getLogger(name)
