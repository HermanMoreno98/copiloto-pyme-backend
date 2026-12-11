"""Errores de la aplicación y su traducción a respuestas HTTP con un contrato único."""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from opentelemetry import trace

logger = logging.getLogger(__name__)


class AppError(Exception):
    """Error controlado: se expone al cliente con un código estable y un mensaje legible."""

    status_code = 500
    codigo = "ERROR_INTERNO"

    def __init__(self, mensaje: str):
        super().__init__(mensaje)
        self.mensaje = mensaje


class SesionNoEncontrada(AppError):
    status_code = 404
    codigo = "SESION_NO_ENCONTRADA"


class AprobacionNoEncontrada(AppError):
    status_code = 404
    codigo = "APROBACION_NO_ENCONTRADA"


class ServicioIANoDisponible(AppError):
    status_code = 503
    codigo = "SERVICIO_IA_NO_DISPONIBLE"


class GuardrailNoDisponible(AppError):
    status_code = 503
    codigo = "GUARDRAIL_NO_DISPONIBLE"


class TiempoAgotado(AppError):
    status_code = 504
    codigo = "TIEMPO_AGOTADO"


class ClienteNoEncontrado(AppError):
    status_code = 404
    codigo = "CLIENTE_NO_ENCONTRADO"


class ClienteYaExiste(AppError):
    status_code = 409
    codigo = "CLIENTE_YA_EXISTE"


class ArchivoInvalido(AppError):
    status_code = 415
    codigo = "ARCHIVO_INVALIDO"


class DocumentoRechazado(AppError):
    status_code = 422
    codigo = "DOCUMENTO_RECHAZADO"


class ExtraccionNoDisponible(AppError):
    status_code = 503
    codigo = "DOCUMENT_INTELLIGENCE_NO_DISPONIBLE"


def _trace_id() -> str | None:
    contexto = trace.get_current_span().get_span_context()
    return format(contexto.trace_id, "032x") if contexto.is_valid else None


def _respuesta(status: int, codigo: str, mensaje: str, detalle=None) -> JSONResponse:
    cuerpo = {"error": {"codigo": codigo, "mensaje": mensaje, "trace_id": _trace_id()}}
    if detalle is not None:
        cuerpo["error"]["detalle"] = detalle
    return JSONResponse(status_code=status, content=cuerpo)


def registrar_manejadores(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError):
        return _respuesta(exc.status_code, exc.codigo, exc.mensaje)

    @app.exception_handler(RequestValidationError)
    async def _validacion(_: Request, exc: RequestValidationError):
        detalle = [{"campo": ".".join(str(p) for p in e["loc"][1:]), "problema": e["msg"]} for e in exc.errors()]
        return _respuesta(422, "ENTRADA_INVALIDA", "La solicitud no cumple el contrato de la API.", detalle)

    @app.exception_handler(Exception)
    async def _inesperado(_: Request, exc: Exception):
        logger.exception("Error no controlado", exc_info=exc)
        return _respuesta(500, "ERROR_INTERNO", "Ocurrió un error inesperado. El detalle quedó registrado en la traza.")
