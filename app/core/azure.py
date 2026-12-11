"""Clientes de Azure compartidos por el proceso. Autenticación con Entra ID (sin API keys)."""

from functools import lru_cache

from agent_framework.openai import OpenAIChatClient, OpenAIEmbeddingClient
from azure.identity import DefaultAzureCredential
from azure.identity.aio import DefaultAzureCredential as AsyncDefaultAzureCredential

from app.core.config import Settings


@lru_cache
def credencial() -> DefaultAzureCredential:
    return DefaultAzureCredential()


@lru_cache
def credencial_async() -> AsyncDefaultAzureCredential:
    return AsyncDefaultAzureCredential()


def cliente_chat(settings: Settings) -> OpenAIChatClient:
    return OpenAIChatClient(
        model=settings.foundry_model_deployment,
        base_url=settings.foundry_model_endpoint,
        credential=credencial(),
    )


def cliente_embeddings(settings: Settings) -> OpenAIEmbeddingClient:
    return OpenAIEmbeddingClient(
        model=settings.foundry_embedding_deployment,
        base_url=settings.foundry_model_endpoint,
        credential=credencial(),
    )
