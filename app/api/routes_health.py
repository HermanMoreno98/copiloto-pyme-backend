from fastapi import APIRouter, Depends, Response

from app import __version__
from app.api.dependencies import get_health
from app.schemas.health import HealthResponse

router = APIRouter(tags=["Salud"])


@router.get("/health", response_model=HealthResponse, summary="Liveness: el proceso responde")
async def liveness() -> HealthResponse:
    return HealthResponse(estado="ok", version=__version__)


@router.get("/health/ready", response_model=HealthResponse, summary="Readiness: estado de cada dependencia")
async def readiness(response: Response, verificador=Depends(get_health)) -> HealthResponse:
    resultado = await verificador.verificar()
    if resultado.estado == "error":
        response.status_code = 503
    return resultado
