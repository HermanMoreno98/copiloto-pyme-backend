"""Extracción de facturas con Azure AI Document Intelligence (prebuilt-invoice), como en el Laboratorio 1.

Devuelve la factura con el mismo esquema que usan las reglas V1-V7 (incluida la confianza de los campos
de V1 a V3 para la regla V7) y el texto completo del documento, que se revisa con Prompt Shields.
"""

from dataclasses import dataclass

from azure.ai.documentintelligence.aio import DocumentIntelligenceAdministrationClient, DocumentIntelligenceClient

from app.core.azure import credencial_async
from app.core.config import Settings
from app.core.telemetry import span_componente

MODELO = "prebuilt-invoice"
CAMPOS_V7 = ["VendorTaxId", "InvoiceDate", "SubTotal", "TotalTax", "InvoiceTotal"]   # campos de las reglas V1 a V3


@dataclass
class FacturaExtraida:
    datos: dict
    texto: str
    confianza_documento: float | None


def _valor(campos: dict, nombre: str):
    campo = campos.get(nombre) or {}
    if "valueCurrency" in campo:
        return campo["valueCurrency"].get("amount")
    for clave in ("valueString", "valueDate", "valueNumber"):
        if clave in campo:
            return " ".join(str(campo[clave]).split())
    return " ".join(campo["content"].split()) if campo.get("content") else None


def mapear_factura(resultado: dict) -> dict:
    """Convierte el resultado de prebuilt-invoice al esquema de facturas del Copiloto."""
    documentos = resultado.get("documents") or []
    if not documentos:
        raise ValueError("Document Intelligence no reconoció una factura en el archivo.")
    campos = documentos[0].get("fields") or {}
    items = [_valor(i.get("valueObject", {}), "Amount") for i in (campos.get("Items") or {}).get("valueArray", [])]
    return {
        "numero": _valor(campos, "InvoiceId"),
        "ruc_emisor": _valor(campos, "VendorTaxId"),
        "emisor": _valor(campos, "VendorName"),
        "ruc_cliente": _valor(campos, "CustomerTaxId") or "",
        "cliente": _valor(campos, "CustomerName"),
        "fecha_emision": _valor(campos, "InvoiceDate"),
        "moneda": (campos.get("InvoiceTotal") or {}).get("valueCurrency", {}).get("currencyCode", "PEN"),
        "items": items,
        "subtotal": _valor(campos, "SubTotal"),
        "igv": _valor(campos, "TotalTax"),
        "total": _valor(campos, "InvoiceTotal"),
        "confianza": {c: round(campos[c]["confidence"], 3) for c in CAMPOS_V7
                      if c in campos and campos[c].get("confidence") is not None},
    }


class ExtractorFacturas:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.cliente = DocumentIntelligenceClient(settings.document_intelligence_endpoint, credencial_async())

    async def extraer(self, contenido: bytes, nombre_archivo: str) -> FacturaExtraida:
        with span_componente("document.extraction", self.settings, **{
            "document.model": MODELO, "document.name": nombre_archivo, "document.size_bytes": len(contenido),
        }) as span:
            poller = await self.cliente.begin_analyze_document(MODELO, body=contenido, content_type="application/octet-stream")
            resultado = (await poller.result()).as_dict()
            datos = mapear_factura(resultado)
            confianza = (resultado.get("documents") or [{}])[0].get("confidence")
            span.set_attribute("document.invoice_id", str(datos["numero"]))
            span.set_attribute("document.vendor_tax_id", str(datos["ruc_emisor"]))
            span.set_attribute("document.low_confidence_fields", [c for c, v in datos["confianza"].items() if v < 0.80])
            return FacturaExtraida(datos=datos, texto=resultado.get("content") or "", confianza_documento=confianza)

    async def verificar(self) -> str:
        async with DocumentIntelligenceAdministrationClient(self.settings.document_intelligence_endpoint,
                                                            credencial_async()) as admin:
            detalles = await admin.get_resource_details()
        return f"{MODELO} · {detalles.custom_document_models.count} modelos personalizados"

    async def cerrar(self) -> None:
        await self.cliente.close()
