"""Contrato de almacenamiento de documentos (PDF de facturas) y registros (JSON).

El resto de la aplicación solo conoce esta interfaz. Hoy se usa la implementación local; para usar
Azure Blob Storage basta con STORAGE_BACKEND=blob (requiere el rol Storage Blob Data Contributor).
"""

from typing import Protocol


class AlmacenDocumentos(Protocol):
    nombre: str

    async def guardar(self, ruta: str, contenido: bytes, content_type: str) -> str:
        """Guarda el contenido y devuelve una referencia legible (ruta local o URL del blob)."""
        ...

    async def leer(self, ruta: str) -> bytes: ...

    async def listar(self, prefijo: str) -> list[str]: ...

    async def verificar(self) -> str:
        """Comprueba que el almacén está disponible y devuelve un detalle para /health/ready."""
        ...

    async def cerrar(self) -> None: ...
