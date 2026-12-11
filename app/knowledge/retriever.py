"""Recuperador de conocimiento sobre Azure AI Search.

Genera el embedding de la consulta (text-embedding-3-small) y busca en AI Search. Cada búsqueda queda
trazada en el span `rag.retrieval` (Laboratorio 6). Si AI Search no responde, se lanza
`ConocimientoNoDisponible` y la Tool informa al agente que no puede consultar la política: no se inventa.
"""

import logging
from dataclasses import dataclass

from agent_framework.openai import OpenAIEmbeddingClient

from app.core.config import Settings
from app.core.telemetry import span_componente
from app.knowledge.base import Fragmento, MotorConocimiento

logger = logging.getLogger(__name__)


class ConocimientoNoDisponible(Exception):
    """La base de conocimiento (Azure AI Search) no respondió."""


@dataclass
class ResultadoBusqueda:
    fragmentos: list[Fragmento]
    backend: str


class Recuperador:
    def __init__(self, settings: Settings, embeddings: OpenAIEmbeddingClient, motor: MotorConocimiento):
        self.settings = settings
        self.embeddings = embeddings
        self.motor = motor

    async def buscar(self, consulta: str, top_k: int = 3, categoria: str = "politica") -> ResultadoBusqueda:
        with span_componente("rag.retrieval", self.settings, **{
            "rag.vector_db": "Azure AI Search", "rag.collection": self.settings.ai_search_index,
            "rag.query.text": consulta, "rag.top_k": top_k, "rag.filter.category": categoria,
            "rag.embedding_model": self.settings.foundry_embedding_deployment,
        }) as span:
            try:
                vector = (await self.embeddings.get_embeddings([consulta]))[0].vector
                fragmentos = await self.motor.buscar(consulta, vector, top_k, categoria)
            except Exception as exc:
                logger.warning("Base de conocimiento no disponible: %s", exc)
                span.set_attribute("rag.retrieval.status", "error")
                span.set_attribute("rag.error.type", type(exc).__name__)
                raise ConocimientoNoDisponible(str(exc)) from exc

            span.set_attribute("rag.backend", self.motor.nombre)
            span.set_attribute("rag.retrieval.results_count", len(fragmentos))
            span.set_attribute("rag.chunks.ids", [f.id for f in fragmentos])
            span.set_attribute("rag.chunks.sources", [f.fuente for f in fragmentos])
            span.set_attribute("rag.chunks.sections", [f.seccion for f in fragmentos])
            span.set_attribute("rag.chunks.content", [f.texto[:600] for f in fragmentos])
            span.set_attribute("rag.chunks.reranker_scores", [f.puntaje for f in fragmentos])
            if fragmentos:
                span.set_attribute("rag.retrieval.reranker_score.max", max(f.puntaje for f in fragmentos))
            span.set_attribute("rag.retrieval.status", "success")
            return ResultadoBusqueda(fragmentos, self.motor.nombre)
