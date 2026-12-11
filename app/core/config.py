"""Configuración del servicio: se lee de variables de entorno (.env) y se valida al arrancar."""

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BASE_DIR / ".env", env_file_encoding="utf-8", extra="ignore")

    # Identidad del agente
    agent_name: str = "CopilotoOfertaPyme"
    team_id: str = "GRUPO_02"

    # Microsoft Foundry (LLM + embeddings, mismo recurso)
    foundry_model_endpoint: str
    foundry_model_deployment: str = "gpt-5.6-luna"
    foundry_embedding_deployment: str = "text-embedding-3-small"

    # Guardrails (Azure AI Content Safety)
    guardrails_enabled: bool = True
    content_safety_endpoint: str
    content_safety_blocklist: str = "bap_oferta_pyme_facturas"
    content_safety_umbral_severidad: int = Field(4, ge=0, le=6)

    # Conocimiento (Azure AI Search: búsqueda híbrida + reranker semántico)
    ai_search_endpoint: str
    ai_search_index: str = "g02-oferta-pyme"
    ai_search_semantic_config: str = "semantica-politica"

    # Documentos: extracción de facturas con Azure AI Document Intelligence (prebuilt-invoice)
    document_intelligence_endpoint: str
    max_archivo_mb: float = 10.0

    # Almacenamiento de documentos y registros: local hoy; Blob Storage (Entra ID) cuando se asigne el rol
    storage_backend: Literal["local", "blob"] = "local"
    storage_local_dir: Path = BASE_DIR / "almacen"
    blob_account_url: str | None = None
    blob_container: str = "g02-oferta-pyme"

    # Datos simulados y conocimiento fuente
    data_dir: Path = BASE_DIR / "data"

    # Memoria y compactación (Laboratorio 2: 20 interacciones = 40 mensajes)
    memory_target_messages: int = 40
    memory_threshold: int = 10

    # Observabilidad
    telemetry_enabled: bool = True
    applicationinsights_connection_string: str | None = None
    insights_subscription_id: str | None = None
    insights_resource_group: str | None = None
    insights_app_name: str | None = None
    precio_input_usd_1m: float | None = None
    precio_output_usd_1m: float | None = None

    # Servicio
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:5173"]
    agent_timeout_s: float = 120.0

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _separar_origenes(cls, valor):
        if isinstance(valor, str) and not valor.strip().startswith("["):
            return [o.strip() for o in valor.split(",") if o.strip()]
        return valor

    @field_validator("data_dir", "storage_local_dir", mode="after")
    @classmethod
    def _ruta_absoluta(cls, valor: Path) -> Path:
        return valor if valor.is_absolute() else BASE_DIR / valor

    @field_validator("precio_input_usd_1m", "precio_output_usd_1m", mode="before")
    @classmethod
    def _vacio_es_none(cls, valor):
        return None if valor in ("", None) else valor


@lru_cache
def get_settings() -> Settings:
    return Settings()
