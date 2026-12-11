"""Evidencia de cada request (Tools ejecutadas y fragmentos recuperados).

Se guarda en un ContextVar en lugar de listas globales: cada request ve solo su propia evidencia,
aunque varias sesiones usen el agente al mismo tiempo. Es la misma información que el Laboratorio 5
usó para el LLM-as-a-Judge (tool_calls y retrieved_contexts).
"""

from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any


@dataclass
class LlamadaTool:
    nombre: str
    argumentos: dict[str, Any]
    estado: str = "success"
    duracion_ms: float | None = None
    resultado: dict[str, Any] | None = None   # solo para Tools cuyo resultado se muestra estructurado (calcular_oferta)


@dataclass
class Evidencia:
    tools: list[LlamadaTool] = field(default_factory=list)
    fragmentos: list[dict[str, Any]] = field(default_factory=list)
    rag_backend: str | None = None


_evidencia: ContextVar[Evidencia | None] = ContextVar("evidencia", default=None)


def iniciar() -> Evidencia:
    evidencia = Evidencia()
    _evidencia.set(evidencia)
    return evidencia


def actual() -> Evidencia:
    evidencia = _evidencia.get()
    if evidencia is None:   # Tool ejecutada fuera de un request (pruebas o scripts)
        evidencia = iniciar()
    return evidencia
