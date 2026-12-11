"""Azure Blob Storage con Entra ID (DefaultAzureCredential, sin claves de cuenta).

Requiere que la identidad tenga el rol "Storage Blob Data Contributor" sobre la cuenta o el contenedor.
Con el rol del curso (solo administración) las operaciones sobre blobs devuelven AuthorizationPermissionMismatch.
"""

from azure.core.exceptions import ResourceExistsError
from azure.storage.blob import ContentSettings
from azure.storage.blob.aio import BlobServiceClient

from app.core.azure import credencial_async


class AlmacenBlob:
    nombre = "blob"

    def __init__(self, account_url: str, contenedor: str):
        self.servicio = BlobServiceClient(account_url, credential=credencial_async())
        self.contenedor = self.servicio.get_container_client(contenedor)

    async def guardar(self, ruta: str, contenido: bytes, content_type: str) -> str:
        blob = self.contenedor.get_blob_client(ruta)
        await blob.upload_blob(contenido, overwrite=True, content_settings=ContentSettings(content_type=content_type))
        return blob.url

    async def leer(self, ruta: str) -> bytes:
        descarga = await self.contenedor.get_blob_client(ruta).download_blob()
        return await descarga.readall()

    async def listar(self, prefijo: str) -> list[str]:
        return [b.name async for b in self.contenedor.list_blobs(name_starts_with=prefijo)]

    async def verificar(self) -> str:
        try:
            await self.contenedor.create_container()
        except ResourceExistsError:
            pass
        # Una lectura real de datos: falla si la identidad no tiene el rol de datos sobre blobs.
        _ = [b async for b in self.contenedor.list_blobs(results_per_page=1)][:1]
        return f"contenedor {self.contenedor.container_name}"

    async def cerrar(self) -> None:
        await self.servicio.close()
