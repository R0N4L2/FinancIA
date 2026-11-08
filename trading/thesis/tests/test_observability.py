import json
import logging

from opentelemetry import trace

from thesis.log import JsonFormatter, get_logger
from thesis.telemetry import init_tracing


def test_tracing_is_a_noop_without_phoenix():
    t = init_tracing(endpoint=None, service="thesis-test")
    with t.start_as_current_span("x") as span:
        assert not span.get_span_context().is_valid   # sin exportador: no se crean trazas reales


def test_tracing_with_endpoint_creates_real_spans():
    t = init_tracing(endpoint="http://127.0.0.1:9", service="thesis-test")   # puerto cerrado: no importa
    with t.start_as_current_span("x") as span:
        assert span.get_span_context().is_valid


def _format(record_msg: str, **extra) -> dict:
    rec = logging.LogRecord("thesis", logging.INFO, __file__, 1, record_msg, None, None)
    for k, v in extra.items():
        setattr(rec, k, v)
    return json.loads(JsonFormatter().format(rec))


def test_log_lines_are_json_with_trace_id():
    t = init_tracing(endpoint="http://127.0.0.1:9", service="thesis-test")
    with t.start_as_current_span("decision") as span:
        line = _format("hola", symbol="BTC/USDT")
        assert line["trace_id"] == format(span.get_span_context().trace_id, "032x")
    assert line["msg"] == "hola" and line["level"] == "INFO" and line["symbol"] == "BTC/USDT"


def test_log_without_span_has_no_trace_id():
    assert _format("fuera de traza").get("trace_id") is None


def test_secrets_never_reach_the_logs():
    line = _format("clave sk-ant-api03-abcdefghijklmnop usada", api_key="sk-ant-xyz123456789")
    assert "sk-ant" not in json.dumps(line)


def test_get_logger_is_configured_once():
    a, b = get_logger("thesis.a"), get_logger("thesis.a")
    assert a is b and any(isinstance(h.formatter, JsonFormatter) for h in logging.getLogger("thesis").handlers)
    trace.get_tracer_provider()   # no falla tras inicializar


def test_traces_go_to_the_thesis_project_in_phoenix():
    import thesis.telemetry as tm
    init_tracing(endpoint="http://127.0.0.1:9", service="thesis-test")
    attrs = tm._provider.resource.attributes
    assert attrs["openinference.project.name"] == attrs["service.name"]
