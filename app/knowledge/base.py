"""Contrato de la búsqueda de conocimiento (implementado con Azure AI Search)."""

from dataclasses import asdict, dataclass
from typing import Protocol


@dataclass
class Fragmento:
    id: str
    texto: str
    fuente: str
    seccion: str
    pagina: int | None
    puntaje: float           # puntaje del reranker semántico de AI Search (0 a 4)
    extracto: str            # texto breve para citar en la respuesta

    def a_dict(self) -> dict:
        return asdict(self)


class MotorConocimiento(Protocol):
    nombre: str

    async def buscar(self, consulta: str, vector: list[float], top_k: int, categoria: str) -> list[Fragmento]: ...

    async def contar(self) -> int: ...


def extracto_de(texto: str, limite: int = 280) -> str:
    """Primer párrafo con contenido después del encabezado de contexto del chunk (Laboratorio 3)."""
    cuerpo = texto.split("\n\n", 1)[-1].strip()
    return cuerpo if len(cuerpo) <= limite else cuerpo[:limite].rsplit(" ", 1)[0] + "…"
