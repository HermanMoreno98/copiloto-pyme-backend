"""Datos SIMULADOS del banco: base de demo (JSON) + clientes y facturas registrados desde la interfaz.

Sustituye a los sistemas del banco en este proyecto. Los registros nuevos se guardan además en el almacén
de documentos (local o Blob Storage) y se recargan al iniciar el servicio.

Cada factura indica qué cliente la PRESENTA (`presentada_por`). Así la regla V1 puede detectar facturas
que el cliente presenta pero no emitió (por ejemplo, facturas de compra).
"""

import json
from copy import deepcopy
from pathlib import Path

from app.core.config import get_settings

_estado: dict[str, list[dict] | dict | None] = {"clientes": None, "facturas": None, "tipos_cambio": None}


def _leer(nombre: str):
    ruta: Path = get_settings().data_dir / "demo" / nombre
    return json.loads(ruta.read_text(encoding="utf-8"))


def _cargar() -> None:
    if _estado["clientes"] is None:
        _estado["clientes"] = [{**c, "origen": "demo"} for c in _leer("clientes_demo.json")]
        _estado["facturas"] = [{**f, "presentada_por": f["ruc_emisor"], "origen": "demo"} for f in _leer("facturas_demo.json")]
        _estado["tipos_cambio"] = _leer("tipos_cambio_demo.json")


def clientes() -> list[dict]:
    _cargar()
    return _estado["clientes"]


def facturas() -> list[dict]:
    _cargar()
    return _estado["facturas"]


def tipos_cambio() -> dict:
    _cargar()
    return _estado["tipos_cambio"]


def buscar_cliente(ruc: str) -> dict | None:
    return next((c for c in clientes() if c["ruc"] == ruc), None)


def facturas_presentadas(ruc: str) -> list[dict]:
    return [f for f in facturas() if f.get("presentada_por") == ruc]


def registrar_cliente(perfil: dict) -> dict:
    """Agrega o actualiza un cliente registrado. Los clientes de la base de demo no se sobrescriben."""
    _cargar()
    perfil = {**deepcopy(perfil), "origen": "registrado"}
    _estado["clientes"] = [c for c in clientes() if c["ruc"] != perfil["ruc"]] + [perfil]
    return perfil


def registrar_factura(factura: dict) -> dict:
    """Agrega una factura extraída de un documento. No se descartan duplicados: los detecta la regla V4."""
    _cargar()
    factura = {**deepcopy(factura), "origen": "registrado"}
    facturas().append(factura)
    return factura


def reiniciar() -> None:
    """Vuelve a la base de demo (usado por las pruebas)."""
    for clave in _estado:
        _estado[clave] = None
