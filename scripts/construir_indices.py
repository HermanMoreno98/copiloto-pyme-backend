"""Construye la base de conocimiento del Copiloto en Azure AI Search a partir de data/conocimiento/chunks.json.

Crea un índice con búsqueda híbrida (texto + vector HNSW coseno) y configuración semántica, y sube los chunks
con sus embeddings. Los chunks provienen del Laboratorio 3 (chunking por sección de la política y una factura
por chunk) y los embeddings se generan con text-embedding-3-small. El script es idempotente: recrea el índice.

Uso:
    python -m scripts.construir_indices
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from azure.search.documents import SearchClient
from azure.search.documents.indexes import SearchIndexClient
from azure.search.documents.indexes.models import (
    HnswAlgorithmConfiguration,
    HnswParameters,
    SearchableField,
    SearchField,
    SearchFieldDataType,
    SearchIndex,
    SemanticConfiguration,
    SemanticField,
    SemanticPrioritizedFields,
    SemanticSearch,
    SimpleField,
    VectorSearch,
    VectorSearchProfile,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.azure import cliente_embeddings, credencial  # noqa: E402
from app.core.config import get_settings  # noqa: E402

DIMENSIONES = 1536


def cargar_chunks(settings) -> list[dict]:
    return json.loads((settings.data_dir / "conocimiento" / "chunks.json").read_text(encoding="utf-8"))


async def vectorizar(settings, textos: list[str]) -> list[list[float]]:
    resultado = await cliente_embeddings(settings).get_embeddings(textos)
    return [item.vector for item in resultado]


def definir_indice(settings) -> SearchIndex:
    campos = [
        SimpleField(name="id", type=SearchFieldDataType.String, key=True),
        SearchableField(name="contenido", type=SearchFieldDataType.String, analyzer_name="es.microsoft"),
        SearchField(name="contenido_vector", type=SearchFieldDataType.Collection(SearchFieldDataType.Single),
                    searchable=True, vector_search_dimensions=DIMENSIONES, vector_search_profile_name="perfil-hnsw"),
        SearchableField(name="titulo", type=SearchFieldDataType.String, analyzer_name="es.microsoft"),
        SearchableField(name="seccion", type=SearchFieldDataType.String, filterable=True, analyzer_name="es.microsoft"),
        SimpleField(name="fuente", type=SearchFieldDataType.String, filterable=True),
        SimpleField(name="pagina", type=SearchFieldDataType.Int32, filterable=True),
        SimpleField(name="numero_chunk", type=SearchFieldDataType.Int32),
        SimpleField(name="categoria", type=SearchFieldDataType.String, filterable=True, facetable=True),
        SimpleField(name="tipo_documento", type=SearchFieldDataType.String, filterable=True),
        SimpleField(name="documento_id", type=SearchFieldDataType.String, filterable=True),
        SimpleField(name="ruc_emisor", type=SearchFieldDataType.String, filterable=True),
        SimpleField(name="moneda", type=SearchFieldDataType.String, filterable=True),
        SimpleField(name="periodo", type=SearchFieldDataType.String, filterable=True),
    ]
    return SearchIndex(
        name=settings.ai_search_index,
        fields=campos,
        vector_search=VectorSearch(
            algorithms=[HnswAlgorithmConfiguration(name="hnsw-coseno", parameters=HnswParameters(metric="cosine"))],
            profiles=[VectorSearchProfile(name="perfil-hnsw", algorithm_configuration_name="hnsw-coseno")],
        ),
        semantic_search=SemanticSearch(configurations=[SemanticConfiguration(
            name=settings.ai_search_semantic_config,
            prioritized_fields=SemanticPrioritizedFields(
                title_field=SemanticField(field_name="seccion"),
                content_fields=[SemanticField(field_name="contenido")],
            ),
        )]),
    )


def documento_busqueda(chunk: dict, vector: list[float]) -> dict:
    m = chunk["metadata"]
    return {
        "id": chunk["id"], "contenido": chunk["texto"], "contenido_vector": vector,
        "titulo": m.get("titulo"), "seccion": m.get("seccion"), "fuente": m.get("fuente"),
        "pagina": m.get("pagina"), "numero_chunk": m.get("numero_chunk"), "categoria": m.get("categoria"),
        "tipo_documento": m.get("tipo_documento"), "documento_id": m.get("documento_id"),
        "ruc_emisor": m.get("ruc_emisor"), "moneda": m.get("moneda"), "periodo": m.get("periodo"),
    }


def construir_ai_search(settings, chunks: list[dict], vectores: list[list[float]]) -> None:
    indices = SearchIndexClient(settings.ai_search_endpoint, credencial())
    if settings.ai_search_index in list(indices.list_index_names()):
        indices.delete_index(settings.ai_search_index)
    indices.create_index(definir_indice(settings))
    cliente = SearchClient(settings.ai_search_endpoint, settings.ai_search_index, credencial())
    resultado = cliente.upload_documents([documento_busqueda(c, v) for c, v in zip(chunks, vectores, strict=False)])
    fallidos = [r.key for r in resultado if not r.succeeded]
    if fallidos:
        raise RuntimeError(f"No se indexaron: {fallidos}")
    print(f"✅ AI Search: índice '{settings.ai_search_index}' con {len(chunks)} documentos")


def main() -> None:
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()

    settings = get_settings()
    chunks = cargar_chunks(settings)
    vectores = asyncio.run(vectorizar(settings, [c["texto"] for c in chunks]))
    print(f"Chunks: {len(chunks)} · vectores de {len(vectores[0])} dimensiones ({settings.foundry_embedding_deployment})")
    construir_ai_search(settings, chunks, vectores)


if __name__ == "__main__":
    main()
