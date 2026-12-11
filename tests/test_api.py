"""Contrato de la API con un servicio falso (sin Azure ni LLM)."""

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.errors import ServicioIANoDisponible, SesionNoEncontrada
from app.main import create_app
from app.schemas.chat import Aprobacion, ChatResponse, Metricas
from app.schemas.health import HealthResponse

SESION = "a" * 32


class ServicioFalso:
    def __init__(self):
        self.fallar = False

    async def chat(self, session_id, mensaje):
        if self.fallar:
            raise ServicioIANoDisponible("caído")
        if "calcula" in mensaje.lower():
            return ChatResponse(session_id=SESION, estado="requiere_aprobacion", respuesta="Necesito tu aprobación.",
                                aprobacion=Aprobacion(id="ap-1", tool="calcular_oferta", argumentos={}, detalle=["x"]),
                                metricas=Metricas(latencia_ms=1))
        return ChatResponse(session_id=SESION, estado="ok", etiqueta="EN ALCANCE", respuesta="Hola",
                            metricas=Metricas(latencia_ms=1))

    async def resolver_aprobacion(self, session_id, aprobacion_id, aprobado, comentario):
        return ChatResponse(session_id=session_id, estado="ok", respuesta="Calculado" if aprobado else "Cancelado",
                            metricas=Metricas(latencia_ms=1))

    def historial(self, session_id):
        raise SesionNoEncontrada("no existe")


class SaludFalsa:
    async def verificar(self):
        return HealthResponse(estado="ok", version="test")


@pytest.fixture
def servicio():
    return ServicioFalso()


@pytest.fixture
def cliente(servicio):
    with TestClient(create_app(get_settings(), servicio=servicio, health=SaludFalsa())) as c:
        yield c


def test_liveness(cliente):
    assert cliente.get("/health").json()["estado"] == "ok"


def test_readiness(cliente):
    assert cliente.get("/health/ready").status_code == 200


def test_chat_ok(cliente):
    cuerpo = cliente.post("/api/v1/chat", json={"mensaje": "¿Qué requisitos exige la política?"}).json()
    assert cuerpo["estado"] == "ok" and cuerpo["etiqueta"] == "EN ALCANCE"


def test_chat_requiere_aprobacion_y_se_resuelve(cliente):
    cuerpo = cliente.post("/api/v1/chat", json={"mensaje": "Calcula la oferta"}).json()
    assert cuerpo["estado"] == "requiere_aprobacion"
    final = cliente.post(f"/api/v1/aprobaciones/{cuerpo['aprobacion']['id']}",
                         json={"session_id": SESION, "aprobado": True}).json()
    assert final["respuesta"] == "Calculado"


@pytest.mark.parametrize("cuerpo", [{}, {"mensaje": ""}, {"mensaje": "x" * 2001}, {"mensaje": "hola", "session_id": "no-valido"}])
def test_entrada_invalida_devuelve_422_con_contrato_de_error(cliente, cuerpo):
    respuesta = cliente.post("/api/v1/chat", json=cuerpo)
    assert respuesta.status_code == 422
    assert respuesta.json()["error"]["codigo"] == "ENTRADA_INVALIDA"


def test_servicio_ia_caido_devuelve_503(cliente, servicio):
    servicio.fallar = True
    respuesta = cliente.post("/api/v1/chat", json={"mensaje": "hola"})
    assert respuesta.status_code == 503
    assert respuesta.json()["error"]["codigo"] == "SERVICIO_IA_NO_DISPONIBLE"


def test_sesion_inexistente_devuelve_404(cliente):
    respuesta = cliente.get(f"/api/v1/sesiones/{SESION}")
    assert respuesta.status_code == 404
    assert respuesta.json()["error"]["codigo"] == "SESION_NO_ENCONTRADA"
