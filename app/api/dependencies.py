from fastapi import Request

from app.agent.service import CopilotoService


def get_servicio(request: Request) -> CopilotoService:
    return request.app.state.servicio


def get_health(request: Request):
    return request.app.state.health


def get_documentos(request: Request):
    return request.app.state.documentos
