"""Trazas con OpenTelemetry hacia Phoenix (local). Sin endpoint, no hace nada y no cuesta nada."""
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

_provider: TracerProvider | None = None


def init_tracing(endpoint: str | None, service: str = "thesis") -> trace.Tracer:
    """Devuelve un tracer. Con `endpoint` (p. ej. http://127.0.0.1:6006) exporta por OTLP/HTTP a Phoenix."""
    global _provider
    if not endpoint:
        return trace.NoOpTracer()
    if _provider is None:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        # Phoenix agrupa las trazas por proyecto con openinference.project.name
        _provider = TracerProvider(resource=Resource.create({"service.name": service,
                                                             "openinference.project.name": service}))
        _provider.add_span_processor(BatchSpanProcessor(
            OTLPSpanExporter(endpoint=endpoint.rstrip("/") + "/v1/traces", timeout=5)))
    return _provider.get_tracer(service)
