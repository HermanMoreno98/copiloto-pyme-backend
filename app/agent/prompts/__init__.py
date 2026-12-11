"""Prompts versionados como archivos: cada respuesta registra la versión (hash) del prompt en su traza."""

import hashlib
from functools import lru_cache
from pathlib import Path

DIR = Path(__file__).parent


@lru_cache
def cargar(nombre: str) -> str:
    return (DIR / f"{nombre}.md").read_text(encoding="utf-8").strip()


def version(nombre: str) -> str:
    return hashlib.sha256(cargar(nombre).encode("utf-8")).hexdigest()[:8]
