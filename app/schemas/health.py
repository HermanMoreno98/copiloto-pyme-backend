from typing import Literal

from pydantic import BaseModel


class Dependencia(BaseModel):
    nombre: str
    estado: Literal["ok", "error", "deshabilitado"]
    detalle: str | None = None
    latencia_ms: float | None = None


class HealthResponse(BaseModel):
    estado: Literal["ok", "degradado", "error"]
    version: str
    dependencias: list[Dependencia] = []
