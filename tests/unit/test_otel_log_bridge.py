"""The real setup path attaches the OTLP log bridge when an endpoint is configured.

The ``telemetry`` fixture builds its own handler, so it can't notice when the production path
stops importing: OpenTelemetry 1.46 moved ``LoggingHandler`` out of the SDK, setup's broad
``except`` caught the ImportError, and telemetry quietly turned itself off. This test runs
the production path and fails instead.
"""

from __future__ import annotations

import logging

import pytest

pytest.importorskip("opentelemetry.sdk")

from agentic_auth import observability  # noqa: E402
from agentic_auth.observability import _otel_logs  # noqa: E402
from agentic_auth.observability.config import ObservabilityConfig  # noqa: E402


@pytest.fixture
def clean():
    observability._reset_for_tests()
    yield
    observability._reset_for_tests()


def _cfg() -> ObservabilityConfig:
    return ObservabilityConfig.resolve(
        enabled=True,
        key="0" * 64,
        identity_disclosure=False,
        allow_sample_ratio=1.0,
        service_name="control_plane",
    )


def test_setup_with_an_endpoint_attaches_the_log_bridge(clean, monkeypatch, metrics_registry):
    # Nothing listens here; the batch exporter only connects when it flushes.
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://127.0.0.1:9")
    resolved = observability.setup(
        resolved=_cfg(), install_globally=False, metrics=metrics_registry
    )
    assert resolved.enabled and resolved.state != "setup_failed"
    bridges = [h for h in logging.getLogger().handlers if isinstance(h, _otel_logs.LoggingHandler)]
    assert len(bridges) == 1
    observability._reset_for_tests()
    assert not [h for h in logging.getLogger().handlers if isinstance(h, _otel_logs.LoggingHandler)]


def test_setup_without_an_endpoint_attaches_no_bridge(clean, monkeypatch, metrics_registry):
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_LOGS_ENDPOINT", raising=False)
    resolved = observability.setup(
        resolved=_cfg(), install_globally=False, metrics=metrics_registry
    )
    assert resolved.enabled
    assert not [h for h in logging.getLogger().handlers if isinstance(h, _otel_logs.LoggingHandler)]


def test_the_new_layout_is_used_when_installed():
    """On 1.46+ nothing imports the deprecated ``opentelemetry.sdk._logs`` path."""
    try:
        import opentelemetry.sdk.logs  # noqa: F401
    except ImportError:
        pytest.skip("OpenTelemetry older than 1.46 is installed")
    assert _otel_logs.NEW_LAYOUT is True
    assert _otel_logs.LoggingHandler.__module__ == "opentelemetry.instrumentation.logging.handler"
