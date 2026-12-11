from fastapi import APIRouter, Depends, Path

from app.agent.service import CopilotoService
from app.api.dependencies import get_servicio
from app.schemas.chat import ID_SESION, AprobacionRequest, ChatRequest, ChatResponse, ErrorResponse, HistorialResponse

router = APIRouter(tags=["Copiloto"])
ERRORES = {
    404: {"model": ErrorResponse, "description": "Sesión o aprobación inexistente"},
    422: {"model": ErrorResponse, "description": "Entrada inválida"},
    503: {"model": ErrorResponse, "description": "Servicio de IA o guardrail no disponible"},
    504: {"model": ErrorResponse, "description": "El agente no respondió a tiempo"},
}


@router.post("/chat", response_model=ChatResponse, responses=ERRORES,
             summary="Enviar una consulta al Copiloto")
async def chat(cuerpo: ChatRequest, servicio: CopilotoService = Depends(get_servicio)) -> ChatResponse:
    """Pasa por el guardrail, ejecuta el agente en la sesión indicada y devuelve respuesta, citas, Tools y métricas.

    Si el agente necesita ejecutar `calcular_oferta`, responde `estado = requiere_aprobacion` con el detalle a confirmar.
    """
    return await servicio.chat(cuerpo.session_id, cuerpo.mensaje)


@router.post("/aprobaciones/{aprobacion_id}", response_model=ChatResponse, responses=ERRORES,
             summary="Aprobar o rechazar una acción del agente (HITL)")
async def resolver_aprobacion(cuerpo: AprobacionRequest, aprobacion_id: str = Path(..., max_length=100),
                              servicio: CopilotoService = Depends(get_servicio)) -> ChatResponse:
    return await servicio.resolver_aprobacion(cuerpo.session_id, aprobacion_id, cuerpo.aprobado, cuerpo.comentario)


@router.get("/sesiones/{session_id}", response_model=HistorialResponse, responses={404: ERRORES[404]},
            summary="Historial visible de una sesión")
async def historial(session_id: str = Path(..., pattern=ID_SESION),
                    servicio: CopilotoService = Depends(get_servicio)) -> HistorialResponse:
    return servicio.historial(session_id)


@router.delete("/sesiones/{session_id}", status_code=204, responses={404: ERRORES[404]},
               summary="Cerrar una sesión y liberar su memoria")
async def eliminar(session_id: str = Path(..., pattern=ID_SESION), servicio: CopilotoService = Depends(get_servicio)):
    servicio.eliminar(session_id)
