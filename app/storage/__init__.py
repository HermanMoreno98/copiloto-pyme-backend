from app.core.config import Settings
from app.storage.base import AlmacenDocumentos


def crear_almacen(settings: Settings) -> AlmacenDocumentos:
    if settings.storage_backend == "blob":
        if not settings.blob_account_url:
            raise ValueError("STORAGE_BACKEND=blob requiere BLOB_ACCOUNT_URL")
        from app.storage.blob import AlmacenBlob
        return AlmacenBlob(settings.blob_account_url, settings.blob_container)
    from app.storage.local import AlmacenLocal
    return AlmacenLocal(settings.storage_local_dir)
