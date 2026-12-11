"""Punto de entrada de la API del Copiloto de Oferta Pyme.

Composición de dependencias al arrancar (lifespan):
telemetría -> clientes de Azure -> conocimiento (Azure AI Search) -> Tools -> agente -> guardrail -> servicio
-> documentos (almacén + Document Intelligence) con recarga de los registros previos.
`create_app` acepta un servicio ya construido para poder probar la API sin Azure.
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api import routes_chat, routes_documentos, routes_health
from app.core.config import Settings, get_settings
from app.core.errors import registrar_manejadores

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("copiloto")


async def construir_dependencias(app: FastAPI, settings: Settings) -> None:
    # La telemetría se configura ANTES de crear clientes y agente (indicación del Laboratorio 6).
    from app.core import azure, telemetry
    telemetry.configurar(settings, azure.credencial())

    from app.agent.factory import crear_agente
    from app.agent.service import CopilotoService
    from app.agent.tools import crear_tools
    from app.api.health import VerificadorSalud
    from app.guardrails.content_safety import GuardrailContentSafety
    from app.knowledge.ai_search import MotorAISearch
    from app.knowledge.retriever import Recuperador

    embeddings = azure.cliente_embeddings(settings)
    ai_search = MotorAISearch(settings)
    recuperador = Recuperador(settings, embeddings, ai_search)

    agente = crear_agente(settings, azure.cliente_chat(settings), azure.cliente_chat(settings),
                          crear_tools(settings, recuperador))
    guardrail = GuardrailContentSafety(settings)
    app.state.servicio = CopilotoService(settings, agente, guardrail)

    # Documentos: almacén (local o Blob Storage) + Document Intelligence + Prompt Shields
    from app.documents.extractor import ExtractorFacturas
    from app.documents.service import DocumentosService
    from app.storage import crear_almacen

    almacen = crear_almacen(settings)
    extractor = ExtractorFacturas(settings)
    app.state.documentos = DocumentosService(settings, almacen, extractor, guardrail)
    try:
        clientes, facturas = await app.state.documentos.cargar_registros()
        logger.info("Registros recargados desde el almacén %s: %d clientes, %d facturas", almacen.nombre, clientes, facturas)
    except Exception as exc:   # el almacén no debe impedir que el agente arranque
        logger.warning("No se pudieron recargar los registros del almacén %s: %s", almacen.nombre, exc)

    async def _openai():
        vector = (await embeddings.get_embeddings(["ping"]))[0].vector
        return f"{settings.foundry_model_deployment} · embeddings {len(vector)} dim"

    chequeos = {
        "azure_openai": _openai,
        "ai_search": lambda: _contar(ai_search, settings.ai_search_index),
        "document_intelligence": extractor.verificar,
        "almacenamiento": almacen.verificar,
    }
    if settings.guardrails_enabled:
        chequeos["content_safety"] = lambda: _guardrail(guardrail)
    app.state.health = VerificadorSalud(settings, chequeos)
    app.state.cerrar = [guardrail.cerrar, ai_search.cerrar, extractor.cerrar, almacen.cerrar]
    logger.info("Copiloto listo: conocimiento=AI Search (%s), guardrails=%s", settings.ai_search_index, settings.guardrails_enabled)


async def _contar(motor, nombre: str) -> str:
    return f"{nombre}: {await motor.contar()} documentos"


async def _guardrail(guardrail) -> str:
    await guardrail.verificar_conexion()
    return "Prompt Shields + blocklist + categorías"


def create_app(settings: Settings | None = None, servicio=None, health=None, documentos=None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.cerrar = []
        if servicio is None:
            await construir_dependencias(app, settings)
        else:
            app.state.servicio, app.state.health, app.state.documentos = servicio, health, documentos
        yield
        for cerrar in app.state.cerrar:
            await cerrar()

    app = FastAPI(
        title="Copiloto de Oferta Crediticia Pyme · API",
        version=__version__,
        description=(
            "Agente de IA de Banco Andino del Pacífico (entidad ficticia) que asiste a especialistas a reevaluar "
            "la oferta pyme con facturas electrónicas según POL-CRE-PYME-022. Datos 100 % sintéticos."
        ),
        lifespan=lifespan,
    )
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"])
    registrar_manejadores(app)
    app.include_router(routes_health.router)
    app.include_router(routes_chat.router, prefix="/api/v1")
    app.include_router(routes_documentos.router, prefix="/api/v1")
    return app


app = create_app()
