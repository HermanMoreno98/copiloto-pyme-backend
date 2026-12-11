"""Guardrail de entrada con Azure AI Content Safety (Laboratorio 1), ejecutado ANTES del agente.

Tres controles en paralelo:
1. Prompt Shields: detecta ataques de prompt injection / jailbreak.
2. Blocklist `bap_oferta_pyme_facturas`: fraude documental y evasión de la política.
3. Categorías (odio, sexual, violencia, autolesión) con severidad >= umbral.

Si el servicio no responde, el guardrail falla en modo CERRADO (no se envía el mensaje al agente):
en banca es preferible no responder a responder sin control.
"""

import asyncio
from dataclasses import dataclass, field

import httpx

from app.core.azure import credencial_async
from app.core.config import Settings
from app.core.errors import GuardrailNoDisponible
from app.core.telemetry import span_componente

API_VERSION = "2024-09-01"
SCOPE = "https://cognitiveservices.azure.com/.default"

MENSAJES = {
    "ataque_prompt": "El mensaje intenta modificar las instrucciones del Copiloto, por lo que no se procesó.",
    "blocklist": "El mensaje contiene términos asociados a fraude documental o a evadir la política de crédito.",
    "contenido_danino": "El mensaje contiene contenido no permitido por las políticas de uso del banco.",
}


@dataclass
class ResultadoGuardrail:
    permitido: bool
    motivo: str | None = None
    mensaje: str | None = None
    detalle: dict = field(default_factory=dict)


class GuardrailContentSafety:
    def __init__(self, settings: Settings, timeout_s: float = 10.0):
        self.settings = settings
        self.base = settings.content_safety_endpoint.rstrip("/") + "/contentsafety"
        self.http = httpx.AsyncClient(timeout=timeout_s)

    async def _post(self, ruta: str, cuerpo: dict) -> dict:
        token = await credencial_async().get_token(SCOPE)
        respuesta = await self.http.post(
            f"{self.base}/{ruta}?api-version={API_VERSION}", json=cuerpo,
            headers={"Authorization": f"Bearer {token.token}"},
        )
        respuesta.raise_for_status()
        return respuesta.json()

    async def evaluar(self, texto: str) -> ResultadoGuardrail:
        if not self.settings.guardrails_enabled:
            return ResultadoGuardrail(permitido=True, detalle={"guardrails": "deshabilitados"})

        with span_componente("guardrail.content_safety", self.settings) as span:
            try:
                escudo, analisis = await asyncio.gather(
                    self._post("text:shieldPrompt", {"userPrompt": texto, "documents": []}),
                    self._post("text:analyze", {
                        "text": texto, "blocklistNames": [self.settings.content_safety_blocklist],
                        "haltOnBlocklistHit": False, "outputType": "FourSeverityLevels",
                    }),
                )
            except Exception as exc:
                span.set_attribute("guardrail.status", "error")
                raise GuardrailNoDisponible(
                    "No se pudo verificar el mensaje con Content Safety; por seguridad no se procesó."
                ) from exc

            ataque = bool(escudo.get("userPromptAnalysis", {}).get("attackDetected"))
            coincidencias = [m["blocklistItemText"] for m in analisis.get("blocklistsMatch", [])]
            categorias = {c["category"]: c.get("severity", 0) for c in analisis.get("categoriesAnalysis", [])}
            danino = {c: s for c, s in categorias.items() if s >= self.settings.content_safety_umbral_severidad}

            motivo = "ataque_prompt" if ataque else "blocklist" if coincidencias else "contenido_danino" if danino else None
            detalle = {"ataque_detectado": ataque, "blocklist": coincidencias, "categorias": categorias}

            span.set_attribute("guardrail.attack_detected", ataque)
            span.set_attribute("guardrail.blocklist_matches", coincidencias)
            span.set_attribute("guardrail.max_severity", max(categorias.values(), default=0))
            span.set_attribute("guardrail.decision", motivo or "permitido")
            span.set_attribute("guardrail.status", "success")

            return ResultadoGuardrail(permitido=motivo is None, motivo=motivo,
                                      mensaje=MENSAJES.get(motivo), detalle=detalle)

    async def evaluar_documento(self, texto: str) -> ResultadoGuardrail:
        """Prompt Shields sobre el texto de un documento cargado: detecta instrucciones ocultas
        (prompt injection indirecto) antes de que el contenido llegue al agente."""
        if not self.settings.guardrails_enabled or not texto.strip():
            return ResultadoGuardrail(permitido=True)
        with span_componente("guardrail.document_shield", self.settings) as span:
            try:
                escudo = await self._post("text:shieldPrompt", {
                    "userPrompt": "Factura electrónica cargada por el especialista para la evaluación de un cliente.",
                    "documents": [texto[:10_000]],
                })
            except Exception as exc:
                span.set_attribute("guardrail.status", "error")
                raise GuardrailNoDisponible(
                    "No se pudo verificar el documento con Content Safety; por seguridad no se registró."
                ) from exc
            ataque = any(d.get("attackDetected") for d in escudo.get("documentsAnalysis", []))
            span.set_attribute("guardrail.document_attack_detected", ataque)
            span.set_attribute("guardrail.status", "success")
            if ataque:
                return ResultadoGuardrail(permitido=False, motivo="ataque_documento",
                                          mensaje="El documento contiene instrucciones dirigidas al asistente; no se registró.",
                                          detalle={"ataque_detectado_en_documento": True})
            return ResultadoGuardrail(permitido=True)

    async def verificar_conexion(self) -> bool:
        await self._post("text:shieldPrompt", {"userPrompt": "ping", "documents": []})
        return True

    async def cerrar(self) -> None:
        await self.http.aclose()
