"""Verificación de dependencias (readiness): Azure OpenAI, AI Search, Content Safety y telemetría."""

import asyncio
import time
from collections.abc import Awaitable, Callable

from app import __version__
from app.core import telemetry
from app.core.config import Settings
from app.schemas.health import Dependencia, HealthResponse


class VerificadorSalud:
    def __init__(self, settings: Settings, chequeos: dict[str, Callable[[], Awaitable[str | None]]]):
        self.settings = settings
        self.chequeos = chequeos

    async def _ejecutar(self, nombre: str, chequeo) -> Dependencia:
        inicio = time.perf_counter()
        try:
            detalle = await asyncio.wait_for(chequeo(), timeout=15)
            return Dependencia(nombre=nombre, estado="ok", detalle=detalle,
                               latencia_ms=round((time.perf_counter() - inicio) * 1000, 1))
        except Exception as exc:
            return Dependencia(nombre=nombre, estado="error", detalle=f"{type(exc).__name__}: {str(exc)[:160]}")

    async def verificar(self) -> HealthResponse:
        dependencias = list(await asyncio.gather(*(self._ejecutar(n, c) for n, c in self.chequeos.items())))
        tele = telemetry.estado()
        dependencias.append(Dependencia(nombre="application_insights",
                                        estado="ok" if tele["habilitada"] else "deshabilitado", detalle=tele["detalle"]))
        criticas = {"azure_openai", "ai_search", "content_safety"}   # sin ellas el agente no puede responder
        if any(d.estado == "error" and d.nombre in criticas for d in dependencias):
            estado = "error"
        elif any(d.estado == "error" for d in dependencias):
            estado = "degradado"
        else:
            estado = "ok"
        return HealthResponse(estado=estado, version=__version__, dependencias=dependencias)
