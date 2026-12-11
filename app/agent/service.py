"""Servicio del Copiloto: orquesta guardrail -> agente -> aprobación humana -> respuesta trazada.

Sesiones en memoria del proceso (una por conversación). En producción se reemplazarían por un
almacenamiento compartido (por ejemplo, Cosmos DB) para escalar a varias instancias.
"""

import asyncio
import logging
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime

from agent_framework import Agent, AgentSession, Content, Message
from agent_framework.exceptions import ChatClientContentFilterException, ChatClientException

from app.agent import prompts
from app.core import evidencia as ev
from app.core.config import Settings
from app.core.errors import AprobacionNoEncontrada, ServicioIANoDisponible, SesionNoEncontrada, TiempoAgotado
from app.core.telemetry import span_componente, trace_id_actual
from app.domain import reglas
from app.guardrails.content_safety import GuardrailContentSafety
from app.schemas.chat import (
    Aprobacion,
    ChatResponse,
    Cita,
    Guardrail,
    HistorialResponse,
    LlamadaTool,
    MensajeHistorial,
    Metricas,
)

logger = logging.getLogger(__name__)
ETIQUETA = re.compile(r"^\s*\[(EN ALCANCE|FUERA DE ALCANCE|OTRA ESPECIALIDAD[^\]]*)\]\s*", re.IGNORECASE)


@dataclass
class EstadoSesion:
    sesion: AgentSession
    mensajes: list[MensajeHistorial] = field(default_factory=list)
    pendientes: dict[str, Content] = field(default_factory=dict)

    def anotar(self, rol: str, texto: str) -> None:
        self.mensajes.append(MensajeHistorial(rol=rol, texto=texto, fecha=datetime.now(UTC).isoformat()))


class CopilotoService:
    def __init__(self, settings: Settings, agente: Agent, guardrail: GuardrailContentSafety):
        self.settings = settings
        self.agente = agente
        self.guardrail = guardrail
        self.sesiones: dict[str, EstadoSesion] = {}
        self.version_prompt = prompts.version("system_prompt")

    # ------------------------------------------------------------------ sesiones

    def _sesion(self, session_id: str | None) -> tuple[str, EstadoSesion]:
        if session_id is None:
            session_id = uuid.uuid4().hex
            self.sesiones[session_id] = EstadoSesion(sesion=self.agente.create_session())
        if session_id not in self.sesiones:
            raise SesionNoEncontrada("La sesión no existe o expiró (el servicio se reinició). Inicia una nueva conversación.")
        return session_id, self.sesiones[session_id]

    def historial(self, session_id: str) -> HistorialResponse:
        _, estado = self._sesion(session_id)
        return HistorialResponse(session_id=session_id, mensajes=estado.mensajes,
                                 aprobaciones_pendientes=list(estado.pendientes))

    def eliminar(self, session_id: str) -> None:
        self._sesion(session_id)
        del self.sesiones[session_id]

    # ------------------------------------------------------------------ casos de uso

    async def chat(self, session_id: str | None, mensaje: str) -> ChatResponse:
        session_id, estado = self._sesion(session_id)
        estado.anotar("usuario", mensaje)
        with self._span(session_id, **{"agent.input.query": mensaje}) as span:
            inicio, evidencia = time.perf_counter(), ev.iniciar()

            veredicto = await self.guardrail.evaluar(mensaje)
            if not veredicto.permitido:
                return self._bloqueada(session_id, estado, span, inicio, Guardrail(
                    motivo=veredicto.motivo, mensaje=veredicto.mensaje, detalle=veredicto.detalle))

            if estado.pendientes:   # mensaje nuevo con una aprobación sin resolver: se rechaza la pendiente
                entrada = Message(role="user", contents=[
                    *[c.to_function_approval_response(approved=False) for c in estado.pendientes.values()], mensaje])
                estado.pendientes.clear()
            else:
                entrada = mensaje
            return await self._ejecutar(session_id, estado, entrada, span, inicio, evidencia)

    async def resolver_aprobacion(self, session_id: str, aprobacion_id: str, aprobado: bool,
                                  comentario: str | None) -> ChatResponse:
        session_id, estado = self._sesion(session_id)
        if aprobacion_id not in estado.pendientes:
            raise AprobacionNoEncontrada("La aprobación no existe o ya fue resuelta.")
        estado.anotar("usuario", f"{'Aprobado' if aprobado else 'Rechazado'}{': ' + comentario if comentario else ''}")
        with self._span(session_id, **{"hitl.approval_id": aprobacion_id, "hitl.decision": "aprobado" if aprobado else "rechazado",
                                       "hitl.comentario": comentario or ""}) as span:
            inicio, evidencia = time.perf_counter(), ev.iniciar()
            # El framework espera la respuesta a todas las solicitudes pendientes de esa ejecución.
            respuestas = [c.to_function_approval_response(approved=aprobado) for c in estado.pendientes.values()]
            estado.pendientes.clear()
            return await self._ejecutar(session_id, estado, Message(role="user", contents=respuestas), span, inicio, evidencia)

    # ------------------------------------------------------------------ ejecución del agente

    def _span(self, session_id: str, **atributos):
        return span_componente("agent.execution", self.settings, **{
            "agent.name": self.settings.agent_name, "agent.session_id": session_id,
            "gen_ai.request.model": self.settings.foundry_model_deployment,
            "prompt.version": self.version_prompt, **atributos,
        })

    async def _ejecutar(self, session_id, estado: EstadoSesion, entrada, span, inicio, evidencia) -> ChatResponse:
        try:
            respuesta = await asyncio.wait_for(
                self.agente.run(entrada, session=estado.sesion), timeout=self.settings.agent_timeout_s)
        except TimeoutError as exc:
            span.set_attribute("agent.execution.status", "timeout")
            raise TiempoAgotado(f"El agente no respondió en {self.settings.agent_timeout_s:.0f} s.") from exc
        except ChatClientContentFilterException:
            return self._bloqueada(session_id, estado, span, inicio, Guardrail(
                motivo="filtro_modelo", mensaje="El filtro de contenido del modelo bloqueó la solicitud."))
        except ChatClientException as exc:
            span.set_attribute("agent.execution.status", "error")
            logger.exception("Fallo del servicio de IA")
            raise ServicioIANoDisponible("El servicio de IA no está disponible. Intenta nuevamente en unos segundos.") from exc

        solicitudes = [c for c in respuesta.user_input_requests if c.type == "function_approval_request"]
        aprobacion = None
        if solicitudes:
            for c in solicitudes:
                estado.pendientes[c.id] = c
            aprobacion = self._aprobacion(solicitudes[0])

        texto = (respuesta.text or "").strip()
        if not texto and aprobacion:
            texto = ("[EN ALCANCE]\nYa revisé el perfil y las facturas. Antes de calcular la oferta necesito tu visto bueno: "
                     "revisa el resumen y apruébalo o recházalo.")
        etiqueta, cuerpo = self._separar_etiqueta(texto)
        metricas = self._metricas(respuesta, inicio)
        estado.anotar("copiloto", cuerpo)

        span.set_attribute("agent.output.response", texto[:1200])
        span.set_attribute("agent.output.length", len(texto))
        span.set_attribute("agent.output.label", etiqueta or "sin_etiqueta")
        span.set_attribute("agent.tools.names", [t.nombre for t in evidencia.tools])
        span.set_attribute("agent.rag.contexts_count", len(evidencia.fragmentos))
        span.set_attribute("agent.execution.status", "requiere_aprobacion" if aprobacion else "success")
        for clave, valor in (("gen_ai.usage.input_tokens", metricas.tokens_entrada),
                             ("gen_ai.usage.output_tokens", metricas.tokens_salida),
                             ("agent.tokens.total", metricas.tokens_total),
                             ("agent.cost.estimated_usd", metricas.costo_estimado_usd)):
            if valor is not None:
                span.set_attribute(clave, valor)

        return ChatResponse(
            session_id=session_id, estado="requiere_aprobacion" if aprobacion else "ok", etiqueta=etiqueta,
            respuesta=cuerpo, citas=self._citas(evidencia), aprobacion=aprobacion,
            tools=[LlamadaTool(**t.__dict__) for t in evidencia.tools],
            rag_backend=evidencia.rag_backend, metricas=metricas, trace_id=trace_id_actual(),
        )

    def _bloqueada(self, session_id, estado: EstadoSesion, span, inicio, guardrail: Guardrail) -> ChatResponse:
        estado.anotar("sistema", guardrail.mensaje)
        span.set_attribute("agent.execution.status", "bloqueado")
        span.set_attribute("guardrail.motivo", guardrail.motivo)
        return ChatResponse(
            session_id=session_id, estado="bloqueado", respuesta=guardrail.mensaje, guardrail=guardrail,
            metricas=Metricas(latencia_ms=round((time.perf_counter() - inicio) * 1000, 1)), trace_id=trace_id_actual(),
        )

    # ------------------------------------------------------------------ utilidades

    @staticmethod
    def _aprobacion(solicitud: Content) -> Aprobacion:
        llamada = solicitud.function_call
        argumentos = llamada.parse_arguments() or {}
        detalle = [f"Ejecutar {llamada.name} con {argumentos}."]
        if llamada.name == "calcular_oferta" and argumentos.get("ruc") and argumentos.get("fecha_evaluacion"):
            detalle = reglas.resumen_para_aprobacion(argumentos["ruc"], argumentos["fecha_evaluacion"],
                                                     argumentos.get("plazo_meses"), argumentos.get("tipo_cambio_usd"))
        return Aprobacion(id=solicitud.id, tool=llamada.name, argumentos=argumentos, detalle=detalle)

    @staticmethod
    def _separar_etiqueta(texto: str) -> tuple[str | None, str]:
        coincidencia = ETIQUETA.match(texto)
        if not coincidencia:
            return None, texto
        etiqueta = coincidencia.group(1)
        prefijo, _, agente = etiqueta.partition(":")
        etiqueta = prefijo.strip().upper() + (f": {agente.strip()}" if agente else "")
        return etiqueta, texto[coincidencia.end():].strip()

    @staticmethod
    def _citas(evidencia: ev.Evidencia) -> list[Cita]:
        vistas, citas = set(), []
        for f in evidencia.fragmentos:
            if f["id"] in vistas:
                continue
            vistas.add(f["id"])
            citas.append(Cita(fuente=f["fuente"], seccion=f["seccion"], pagina=f.get("pagina"),
                              extracto=f["extracto"], texto=f["texto"], puntaje=f["puntaje"]))
        return citas

    def _metricas(self, respuesta, inicio: float) -> Metricas:
        uso = respuesta.usage_details or {}
        entrada, salida, total = (uso.get(k) for k in ("input_token_count", "output_token_count", "total_token_count"))
        costo = None
        if entrada is not None and salida is not None and self.settings.precio_input_usd_1m is not None \
                and self.settings.precio_output_usd_1m is not None:
            costo = round(entrada * self.settings.precio_input_usd_1m / 1e6
                          + salida * self.settings.precio_output_usd_1m / 1e6, 6)
        return Metricas(latencia_ms=round((time.perf_counter() - inicio) * 1000, 1), tokens_entrada=entrada,
                        tokens_salida=salida, tokens_total=total, costo_estimado_usd=costo)
