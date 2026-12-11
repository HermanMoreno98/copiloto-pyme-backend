"""Contrato de la API del Copiloto (entrada y salida validadas con Pydantic)."""

from typing import Any, Literal

from pydantic import BaseModel, Field

ID_SESION = r"^[a-f0-9]{32}$"


class ChatRequest(BaseModel):
    session_id: str | None = Field(
        None, pattern=ID_SESION,
        description="Sesión de conversación. Si se omite, se crea una nueva y se devuelve en la respuesta.",
    )
    mensaje: str = Field(..., min_length=1, max_length=2000, description="Consulta del especialista en lenguaje natural.")

    model_config = {"json_schema_extra": {"examples": [
        {"mensaje": "¿Qué requisitos exige la política para reevaluar la oferta de un cliente pyme?"},
        {"mensaje": "Evalúa a Textiles Huancaya, RUC 20999999967, al 05/11/2026 a 24 meses."},
    ]}}


class AprobacionRequest(BaseModel):
    session_id: str = Field(..., pattern=ID_SESION)
    aprobado: bool = Field(..., description="true para ejecutar la acción; false para rechazarla.")
    comentario: str | None = Field(None, max_length=500)


class Cita(BaseModel):
    fuente: str
    seccion: str
    pagina: int | None = None
    extracto: str
    texto: str = Field(description="Fragmento completo recuperado (evidencia para Groundedness).")
    puntaje: float = Field(description="Puntaje del reranker semántico de Azure AI Search (0 a 4).")


class LlamadaTool(BaseModel):
    nombre: str
    argumentos: dict[str, Any]
    estado: str
    duracion_ms: float | None = None
    resultado: dict[str, Any] | None = Field(
        None, description="Resultado estructurado de calcular_oferta (monto, mejora, decisión y pasos).")


class Aprobacion(BaseModel):
    id: str
    tool: str
    argumentos: dict[str, Any]
    detalle: list[str] = Field(description="Lo que el especialista confirma al aprobar (incluye la regla V7).")


class Guardrail(BaseModel):
    motivo: Literal["ataque_prompt", "blocklist", "contenido_danino", "filtro_modelo"]
    mensaje: str
    detalle: dict[str, Any] = {}


class Metricas(BaseModel):
    latencia_ms: float
    tokens_entrada: int | None = None
    tokens_salida: int | None = None
    tokens_total: int | None = None
    costo_estimado_usd: float | None = None


class ChatResponse(BaseModel):
    session_id: str
    estado: Literal["ok", "requiere_aprobacion", "bloqueado"]
    etiqueta: str | None = Field(None, description="EN ALCANCE, FUERA DE ALCANCE u OTRA ESPECIALIDAD: <agente>.")
    respuesta: str
    citas: list[Cita] = []
    tools: list[LlamadaTool] = []
    aprobacion: Aprobacion | None = None
    guardrail: Guardrail | None = None
    rag_backend: str | None = None
    metricas: Metricas
    trace_id: str | None = None


class MensajeHistorial(BaseModel):
    rol: Literal["usuario", "copiloto", "sistema"]
    texto: str
    fecha: str


class HistorialResponse(BaseModel):
    session_id: str
    mensajes: list[MensajeHistorial]
    aprobaciones_pendientes: list[str]


class ErrorDetalle(BaseModel):
    codigo: str
    mensaje: str
    trace_id: str | None = None
    detalle: Any | None = None


class ErrorResponse(BaseModel):
    error: ErrorDetalle
