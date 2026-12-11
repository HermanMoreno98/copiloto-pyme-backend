"""OpenTelemetry -> Azure Application Insights (misma configuración del Laboratorio 6).

Se inicializa una sola vez por proceso. Si falla (sin red o sin permisos), el servicio sigue
funcionando sin exportar trazas: la observabilidad no debe tumbar la demo.
"""

import logging
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager

from opentelemetry import trace

from app.core.config import Settings

logger = logging.getLogger(__name__)
tracer = trace.get_tracer("copiloto-pyme")
_estado = {"habilitada": False, "detalle": "no inicializada"}


def _connection_string(settings: Settings, credential) -> str | None:
    if settings.applicationinsights_connection_string:
        return settings.applicationinsights_connection_string
    if not (settings.insights_subscription_id and settings.insights_resource_group and settings.insights_app_name):
        return None
    from azure.mgmt.applicationinsights import ApplicationInsightsManagementClient

    cliente = ApplicationInsightsManagementClient(credential=credential, subscription_id=settings.insights_subscription_id)
    componente = cliente.components.get(settings.insights_resource_group, settings.insights_app_name)
    return componente.connection_string


def configurar(settings: Settings, credential) -> dict:
    if not settings.telemetry_enabled:
        _estado.update(habilitada=False, detalle="deshabilitada por configuración")
        return _estado
    try:
        os.environ.setdefault("AZURE_EXPERIMENTAL_ENABLE_GENAI_TRACING", "true")
        os.environ.setdefault("OTEL_SEMCONV_STABILITY_OPT_IN", "gen_ai_latest_experimental")
        os.environ.setdefault("OTEL_TRACES_SAMPLER", "always_on")
        os.environ.setdefault("OTEL_SERVICE_NAME", "copiloto-pyme-backend")

        connection_string = _connection_string(settings, credential)
        if not connection_string:
            _estado.update(habilitada=False, detalle="sin connection string de Application Insights")
            return _estado

        from microsoft.opentelemetry import use_microsoft_opentelemetry

        use_microsoft_opentelemetry(
            enable_azure_monitor=True,
            azure_monitor_connection_string=connection_string,
            azure_monitor_exporter_credential=credential,
            enable_console=False,
            instrumentation_options={"agent_framework": {"enabled": True}},
        )
        _estado.update(habilitada=True, detalle=f"exportando a {settings.insights_app_name or 'Application Insights'}")
    except Exception as exc:  # la telemetría nunca debe impedir que el servicio arranque
        logger.warning("Telemetría deshabilitada: %s", exc)
        _estado.update(habilitada=False, detalle=f"error al configurar: {type(exc).__name__}")
    return _estado


def estado() -> dict:
    return dict(_estado)


def trace_id_actual() -> str | None:
    contexto = trace.get_current_span().get_span_context()
    return format(contexto.trace_id, "032x") if contexto.is_valid else None


def atributo_seguro(valor):
    """OpenTelemetry solo acepta str, bool, int, float o listas homogéneas de ellos."""
    if valor is None:
        return "None"
    if isinstance(valor, (str, bool, int, float)):
        return valor
    if isinstance(valor, (list, tuple)) and all(isinstance(v, str) for v in valor):
        return list(valor)
    return str(valor)


@contextmanager
def span_componente(nombre: str, settings: Settings, **atributos) -> Iterator[trace.Span]:
    """Span con los atributos comunes del equipo, duración y estado (patrón del Laboratorio 6)."""
    inicio = time.perf_counter()
    with tracer.start_as_current_span(nombre, record_exception=False, set_status_on_exception=False) as span:
        span.set_attribute("gen_ai.agent.name", settings.agent_name)
        span.set_attribute("course.team", settings.team_id)
        for clave, valor in atributos.items():
            span.set_attribute(clave, atributo_seguro(valor))
        try:
            yield span
        except Exception as exc:
            span.record_exception(exc)
            span.set_status(trace.Status(trace.StatusCode.ERROR, str(exc)))
            raise
        finally:
            span.set_attribute(f"{nombre.split('.')[0]}.duration_ms", round((time.perf_counter() - inicio) * 1000, 2))
