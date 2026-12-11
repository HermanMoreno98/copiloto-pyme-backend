"""Azure AI Search: búsqueda híbrida (BM25 + vector) con reranker semántico y captions para citar.

Los vectores se generan en el backend con text-embedding-3-small (el servicio de búsqueda no tiene
permisos para llamar al modelo de embeddings), igual que en el Laboratorio 3.
"""

from azure.search.documents.aio import SearchClient
from azure.search.documents.models import QueryCaptionType, QueryType, VectorizedQuery

from app.core.azure import credencial_async
from app.core.config import Settings
from app.knowledge.base import Fragmento, extracto_de

CAMPOS = ["id", "contenido", "fuente", "seccion", "pagina"]


class MotorAISearch:
    nombre = "ai_search"

    def __init__(self, settings: Settings):
        self.settings = settings
        self.cliente = SearchClient(settings.ai_search_endpoint, settings.ai_search_index, credencial_async())

    async def buscar(self, consulta: str, vector: list[float], top_k: int, categoria: str) -> list[Fragmento]:
        resultados = await self.cliente.search(
            search_text=consulta,
            vector_queries=[VectorizedQuery(vector=vector, k_nearest_neighbors=max(top_k * 3, 10), fields="contenido_vector")],
            filter=f"categoria eq '{categoria}'",
            query_type=QueryType.SEMANTIC,
            semantic_configuration_name=self.settings.ai_search_semantic_config,
            query_caption=QueryCaptionType.EXTRACTIVE,
            select=CAMPOS,
            top=top_k,
        )
        fragmentos = []
        async for r in resultados:
            # El caption semántico se usa solo si no es el encabezado de contexto del chunk.
            captions = r.get("@search.captions") or []
            caption = (captions[0].text or "").strip() if captions else ""
            extracto = caption if caption and not caption.startswith("Documento:") else extracto_de(r["contenido"])
            fragmentos.append(Fragmento(
                id=r["id"], texto=r["contenido"], fuente=r["fuente"], seccion=r["seccion"], pagina=r.get("pagina"),
                puntaje=round(r.get("@search.reranker_score") or r.get("@search.score") or 0.0, 4), extracto=extracto,
            ))
        return fragmentos

    async def contar(self) -> int:
        return await self.cliente.get_document_count()

    async def cerrar(self) -> None:
        await self.cliente.close()
