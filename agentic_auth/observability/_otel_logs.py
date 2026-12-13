"""The OpenTelemetry logs pieces, from wherever the installed release keeps them.

OpenTelemetry Python 1.46 reorganised the logs SDK:

- ``opentelemetry.sdk._logs`` became ``opentelemetry.sdk.logs`` (the old path is a deprecated
  alias that warns on import).
- ``LoggingHandler``, the bridge from the standard ``logging`` module, left the SDK for the
  ``opentelemetry-instrumentation-logging`` package.
- ``InMemoryLogExporter`` was renamed ``InMemoryLogRecordExporter``.

The ``otel`` extra installs the new layout. Older releases installed some other way still
work: this module picks whichever layout is present, the new one first, so a 1.46+
install never imports the deprecated path.

Import it only where OpenTelemetry is known to be installed: it is part of the optional
observability layer and imports OpenTelemetry at module level.
"""

from __future__ import annotations

import importlib
from typing import Any


def _load(module: str, name: str) -> Any:
    """By name, so a type checker run against one release doesn't flag the other's paths."""
    return getattr(importlib.import_module(module), name)


try:  # 1.46 and later
    importlib.import_module("opentelemetry.sdk.logs")
    NEW_LAYOUT = True
except ImportError:  # 1.45 and earlier
    NEW_LAYOUT = False

_SDK = "opentelemetry.sdk.logs" if NEW_LAYOUT else "opentelemetry.sdk._logs"

LoggerProvider: Any = _load(_SDK, "LoggerProvider")
BatchLogRecordProcessor: Any = _load(f"{_SDK}.export", "BatchLogRecordProcessor")
SimpleLogRecordProcessor: Any = _load(f"{_SDK}.export", "SimpleLogRecordProcessor")
InMemoryLogRecordExporter: Any = _load(
    f"{_SDK}.export", "InMemoryLogRecordExporter" if NEW_LAYOUT else "InMemoryLogExporter"
)

if NEW_LAYOUT:
    try:
        LoggingHandler: Any = _load(
            "opentelemetry.instrumentation.logging.handler", "LoggingHandler"
        )
    except ImportError as exc:  # pragma: no cover - the otel extra installs it
        raise ImportError(
            "OpenTelemetry 1.46+ moved LoggingHandler to opentelemetry-instrumentation-logging. "
            "Install it, or install agentic-auth with the 'otel' extra."
        ) from exc
else:
    LoggingHandler = _load("opentelemetry.sdk._logs", "LoggingHandler")

__all__ = [
    "NEW_LAYOUT",
    "BatchLogRecordProcessor",
    "InMemoryLogRecordExporter",
    "LoggerProvider",
    "LoggingHandler",
    "SimpleLogRecordProcessor",
]
