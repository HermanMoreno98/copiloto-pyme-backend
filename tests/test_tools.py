"""Tools del agente con un recuperador falso (sin Azure)."""

import asyncio
import json

from app.agent.tools import crear_tools
from app.core import evidencia
from app.core.config import get_settings
from app.knowledge.base import Fragmento
from app.knowledge.retriever import ConocimientoNoDisponible, ResultadoBusqueda


class RecuperadorFalso:
    def __init__(self, falla: bool = False):
        self.falla = falla

    async def buscar(self, consulta, top_k=3, categoria="politica"):
        if self.falla:
            raise ConocimientoNoDisponible("AI Search no respondió")
        return ResultadoBusqueda([Fragmento("pol_sec04", "Tabla 4.1 ... Textil y confección | 11%", "Politica.pdf",
                                            "4. Cálculo de la capacidad de pago", 1, 2.97, "Tabla 4.1")], "ai_search")


def _tool(nombre: str, recuperador) -> object:
    return next(t for t in crear_tools(get_settings(), recuperador) if t.name == nombre)


def test_buscar_politica_registra_fragmentos_y_evidencia():
    ev = evidencia.iniciar()
    salida = json.loads(asyncio.run(_tool("buscar_politica", RecuperadorFalso()).func("¿Margen del sector textil?")))
    assert salida["motor"] == "ai_search" and salida["fragmentos"][0]["seccion"].startswith("4.")
    assert ev.rag_backend == "ai_search" and ev.tools[0].nombre == "buscar_politica"


def test_buscar_politica_sin_ai_search_devuelve_error_controlado():
    ev = evidencia.iniciar()
    salida = json.loads(asyncio.run(_tool("buscar_politica", RecuperadorFalso(falla=True)).func("¿Margen del sector textil?")))
    assert "no está disponible" in salida["error"]
    assert ev.tools[0].estado == "error" and ev.fragmentos == []


def test_calcular_oferta_requiere_aprobacion_humana():
    assert _tool("calcular_oferta", RecuperadorFalso()).approval_mode == "always_require"


def test_calcular_oferta_aprobada_confirma_v7():
    salida = json.loads(_tool("calcular_oferta", RecuperadorFalso()).func("20999999967", "2026-11-05", 24, 3.745))
    assert salida["estado"] == "CALCULADO" and salida["paso_5_monto_maximo"] == 21764.88
