"""Registro de clientes y carga de facturas: almacén -> Document Intelligence -> Prompt Shields -> repositorio.

Los registros se guardan como JSON en el mismo almacén de documentos (local o Blob Storage) y se recargan
al iniciar el servicio, para no perder la carga de la demo si la API se reinicia.
"""

import json
import logging
import re
import uuid

from app.core.config import Settings
from app.core.errors import (
    ArchivoInvalido,
    ClienteNoEncontrado,
    ClienteYaExiste,
    DocumentoRechazado,
    ExtraccionNoDisponible,
)
from app.core.telemetry import span_componente, trace_id_actual
from app.documents.extractor import ExtractorFacturas
from app.domain import repositorio
from app.domain.politica import CONFIANZA_MINIMA
from app.guardrails.content_safety import GuardrailContentSafety
from app.schemas.documentos import ClienteRequest, ClienteResumen, FacturaCargada
from app.storage.base import AlmacenDocumentos

logger = logging.getLogger(__name__)
TIPOS_PERMITIDOS = {"application/pdf": ".pdf", "image/png": ".png", "image/jpeg": ".jpg"}


def _nombre_seguro(nombre: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", nombre)[-80:] or "documento"


class DocumentosService:
    def __init__(self, settings: Settings, almacen: AlmacenDocumentos, extractor: ExtractorFacturas,
                 guardrail: GuardrailContentSafety):
        self.settings = settings
        self.almacen = almacen
        self.extractor = extractor
        self.guardrail = guardrail

    # ------------------------------------------------------------------ arranque

    async def cargar_registros(self) -> tuple[int, int]:
        """Recarga en el repositorio los clientes y facturas registrados en sesiones anteriores."""
        clientes = facturas = 0
        for ruta in await self.almacen.listar("registros/clientes"):
            repositorio.registrar_cliente(json.loads(await self.almacen.leer(ruta)))
            clientes += 1
        for ruta in await self.almacen.listar("registros/facturas"):
            repositorio.registrar_factura(json.loads(await self.almacen.leer(ruta)))
            facturas += 1
        return clientes, facturas

    # ------------------------------------------------------------------ clientes

    async def registrar_cliente(self, solicitud: ClienteRequest) -> ClienteResumen:
        existente = repositorio.buscar_cliente(solicitud.ruc)
        if existente and existente.get("origen") == "demo":
            raise ClienteYaExiste(f"El RUC {solicitud.ruc} pertenece a un cliente de la base de demo y no se puede modificar.")
        perfil = solicitud.model_dump(mode="json")
        with span_componente("client.registration", self.settings, **{"client.ruc": solicitud.ruc,
                                                                        "client.update": existente is not None}):
            await self.almacen.guardar(f"registros/clientes/{solicitud.ruc}.json",
                                       json.dumps(perfil, ensure_ascii=False).encode("utf-8"), "application/json")
            repositorio.registrar_cliente(perfil)
        return self._resumen(repositorio.buscar_cliente(solicitud.ruc))

    def listar_clientes(self) -> list[ClienteResumen]:
        return [self._resumen(c) for c in repositorio.clientes()]

    @staticmethod
    def _resumen(cliente: dict) -> ClienteResumen:
        return ClienteResumen(
            ruc=cliente["ruc"], razon_social=cliente["razon_social"], sector=cliente["sector"],
            clasificacion=cliente["clasificacion"], cliente_desde=str(cliente["cliente_desde"]),
            fecha_ultima_evaluacion=str(cliente["fecha_ultima_evaluacion"]), cuotas_vigentes=cliente["cuotas_vigentes"],
            oferta_vigente=cliente["oferta_vigente"], origen=cliente.get("origen", "demo"),
            facturas=len(repositorio.facturas_presentadas(cliente["ruc"])),
        )

    # ------------------------------------------------------------------ facturas

    def listar_facturas(self, ruc: str) -> list[FacturaCargada]:
        if not repositorio.buscar_cliente(ruc):
            raise ClienteNoEncontrado(f"No existe un cliente con RUC {ruc}.")
        return [self._factura(f, ruc) for f in repositorio.facturas_presentadas(ruc)]

    async def cargar_factura(self, ruc: str, nombre_archivo: str, contenido: bytes, content_type: str | None) -> FacturaCargada:
        if not repositorio.buscar_cliente(ruc):
            raise ClienteNoEncontrado(f"Primero registra al cliente con RUC {ruc}.")
        tipo = (content_type or "").split(";")[0].strip().lower()
        if tipo not in TIPOS_PERMITIDOS:
            raise ArchivoInvalido("Formato no admitido: sube la factura en PDF, PNG o JPG.")
        if not contenido:
            raise ArchivoInvalido("El archivo está vacío.")
        if len(contenido) > self.settings.max_archivo_mb * 1024 * 1024:
            raise ArchivoInvalido(f"El archivo supera el límite de {self.settings.max_archivo_mb:.0f} MB.")

        with span_componente("document.upload", self.settings, **{
            "document.client_ruc": ruc, "document.name": nombre_archivo, "document.storage": self.almacen.nombre,
        }) as span:
            # 1. Extracción con Document Intelligence
            try:
                extraida = await self.extractor.extraer(contenido, nombre_archivo)
            except ValueError as exc:
                raise DocumentoRechazado(str(exc)) from exc
            except Exception as exc:
                logger.exception("Fallo de Document Intelligence")
                raise ExtraccionNoDisponible("Document Intelligence no está disponible. Intenta nuevamente.") from exc

            # 2. Prompt Shields sobre el texto del documento (prompt injection indirecto)
            veredicto = await self.guardrail.evaluar_documento(extraida.texto)
            if not veredicto.permitido:
                span.set_attribute("document.status", "rechazado")
                raise DocumentoRechazado(veredicto.mensaje)

            # 3. Almacenamiento del original y del registro extraído
            identificador = uuid.uuid4().hex[:8]
            extension = TIPOS_PERMITIDOS[tipo]
            base = _nombre_seguro(nombre_archivo.rsplit(".", 1)[0])
            documento = await self.almacen.guardar(f"facturas/{ruc}/{identificador}_{base}{extension}", contenido, tipo)
            factura = {**extraida.datos, "presentada_por": ruc, "fuente": nombre_archivo, "documento": documento,
                       "almacen": self.almacen.nombre}
            await self.almacen.guardar(f"registros/facturas/{ruc}/{identificador}.json",
                                       json.dumps(factura, ensure_ascii=False).encode("utf-8"), "application/json")
            repositorio.registrar_factura(factura)

            resultado = self._factura(factura, ruc)
            span.set_attribute("document.invoice_id", str(resultado.numero))
            span.set_attribute("document.observations", resultado.observaciones)
            span.set_attribute("document.status", "registrado")
            return resultado

    @staticmethod
    def _factura(f: dict, ruc: str) -> FacturaCargada:
        baja = [c for c, v in (f.get("confianza") or {}).items() if v < CONFIANZA_MINIMA]
        observaciones = []
        if f.get("ruc_emisor") != ruc:
            observaciones.append(f"V1: el emisor ({f.get('ruc_emisor') or 'no identificado'}) no es el cliente; "
                                 "no sustenta ingresos.")
        repetidas = [x for x in repositorio.facturas_presentadas(ruc) if x.get("numero") == f.get("numero")]
        if f.get("numero") and len(repetidas) > 1:
            observaciones.append(f"V4: la factura {f['numero']} se cargó {len(repetidas)} veces; cuenta una sola vez.")
        if f.get("moneda") == "USD":
            observaciones.append("V6: factura en USD; se convertirá con el tipo de cambio del día de evaluación.")
        if baja:
            observaciones.append(f"V7: confianza menor a 0.80 en {', '.join(baja)}; el especialista debe confirmarlo.")
        return FacturaCargada(
            numero=f.get("numero"), emisor=f.get("emisor"), ruc_emisor=f.get("ruc_emisor"), cliente=f.get("cliente"),
            ruc_cliente=f.get("ruc_cliente"), fecha_emision=f.get("fecha_emision"), moneda=f.get("moneda") or "PEN",
            subtotal=f.get("subtotal"), igv=f.get("igv"), total=f.get("total"), items=len(f.get("items") or []),
            confianza=f.get("confianza") or {}, campos_baja_confianza=baja, observaciones=observaciones,
            documento=f.get("documento") or f.get("fuente") or "", almacen=f.get("almacen") or "demo",
            origen=f.get("origen", "registrado"), trace_id=trace_id_actual(),
        )
