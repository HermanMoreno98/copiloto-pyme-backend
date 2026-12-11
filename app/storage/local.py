"""Almacenamiento en una carpeta local (desarrollo y demo en la laptop del equipo)."""

import asyncio
from pathlib import Path


class AlmacenLocal:
    nombre = "local"

    def __init__(self, raiz: Path):
        self.raiz = raiz.resolve()

    def _ruta(self, ruta: str) -> Path:
        destino = (self.raiz / ruta).resolve()
        if self.raiz not in destino.parents and destino != self.raiz:   # evita escapar de la carpeta (../)
            raise ValueError(f"Ruta fuera del almacén: {ruta}")
        return destino

    async def guardar(self, ruta: str, contenido: bytes, content_type: str) -> str:
        destino = self._ruta(ruta)

        def _escribir():
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_bytes(contenido)

        await asyncio.to_thread(_escribir)
        return str(destino.relative_to(self.raiz))

    async def leer(self, ruta: str) -> bytes:
        return await asyncio.to_thread(self._ruta(ruta).read_bytes)

    async def listar(self, prefijo: str) -> list[str]:
        base = self._ruta(prefijo)

        def _listar():
            if not base.exists():
                return []
            return sorted(str(p.relative_to(self.raiz)) for p in base.rglob("*") if p.is_file())

        return await asyncio.to_thread(_listar)

    async def verificar(self) -> str:
        await asyncio.to_thread(self.raiz.mkdir, parents=True, exist_ok=True)
        return f"carpeta local {self.raiz.name}/"

    async def cerrar(self) -> None:
        return None
