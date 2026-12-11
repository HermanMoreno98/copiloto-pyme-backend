"""Tools del Copiloto (Laboratorio 4) instrumentadas con OpenTelemetry (Laboratorio 6).

Cada Tool:
- delega la lógica en app.domain.reglas (determinista y probada) o en el recuperador de conocimiento;
- abre un span `tool.<nombre>` con entradas, salida recortada, estado y duración;
- registra la llamada en la evidencia del request (para la respuesta de la API y las evals).

`calcular_oferta` requiere APROBACIÓN HUMANA (approval_mode="always_require"): el framework pausa la
ejecución hasta que el especialista aprueba desde la interfaz. Esa aprobación es también la confirmación
de los campos de baja confianza de la regla V7, por eso la lógica se ejecuta con totales_confirmados=True.
"""

import json
import time
from collections.abc import Callable
from typing import Annotated, Any

from agent_framework import FunctionTool, tool
from pydantic import Field

from app.core import evidencia
from app.core.config import Settings
from app.core.evidencia import LlamadaTool
from app.core.telemetry import span_componente
from app.domain import reglas
from app.knowledge.retriever import ConocimientoNoDisponible, Recuperador


def _a_json(datos: dict) -> str:
    return json.dumps(datos, ensure_ascii=False, indent=2)


def _ejecutar(settings: Settings, nombre: str, argumentos: dict[str, Any], logica: Callable[[], dict]) -> str:
    """Patrón común: span + evidencia + serialización, sin cambiar el resultado de la lógica."""
    inicio = time.perf_counter()
    entradas = {f"tool.input.{k}": v for k, v in argumentos.items()}
    with span_componente(f"tool.{nombre}", settings, **{"tool.name": nombre}, **entradas) as span:
        resultado = logica()
        salida = _a_json(resultado)
        estado = "error" if "error" in resultado else "success"
        span.set_attribute("tool.output.text", salida[:1200])
        span.set_attribute("tool.output.length", len(salida))
        span.set_attribute("tool.status", estado)
        if "estado" in resultado:
            span.set_attribute("tool.output.business_status", str(resultado["estado"]))
        if "error" in resultado:
            span.set_attribute("tool.error.type", "validation")
            span.set_attribute("tool.error.message", str(resultado["error"]))
        evidencia.actual().tools.append(LlamadaTool(
            nombre=nombre, argumentos=argumentos, estado=estado,
            duracion_ms=round((time.perf_counter() - inicio) * 1000, 2),
            resultado=resultado if nombre == "calcular_oferta" else None,
        ))
        return salida


def crear_tools(settings: Settings, recuperador: Recuperador) -> list[FunctionTool]:

    @tool(
        name="buscar_politica",
        description=(
            "Busca fragmentos de la política de crédito POL-CRE-PYME-022 (requisitos, reglas V1-V7, cálculo de "
            "capacidad de pago, decisión sobre la oferta y señales de alerta). Úsala para cualquier pregunta sobre "
            "la política y responde solo con los fragmentos devueltos."
        ),
    )
    async def buscar_politica(
        pregunta: Annotated[str, Field(description="Consulta en lenguaje natural sobre la política.")],
        top_k: Annotated[int, Field(description="Cantidad de fragmentos a recuperar (1 a 5).")] = 3,
    ) -> str:
        inicio = time.perf_counter()
        argumentos = {"pregunta": pregunta, "top_k": top_k}
        with span_componente("tool.buscar_politica", settings, **{
            "tool.name": "buscar_politica", "tool.input.pregunta": pregunta, "tool.input.top_k": top_k,
        }) as span:
            busqueda = None
            if not pregunta or len(pregunta.strip()) < 5:
                resultado = {"error": "Escribe una pregunta sobre la política (al menos 5 caracteres)."}
            else:
                try:
                    busqueda = await recuperador.buscar(pregunta, top_k=max(1, min(int(top_k), 5)), categoria="politica")
                except ConocimientoNoDisponible:
                    resultado = {"error": "La base de conocimiento (Azure AI Search) no está disponible en este momento. "
                                          "Informa al especialista que no puedes consultar la política y no respondas "
                                          "con conocimiento propio."}
            if busqueda is not None:
                fragmentos = [f.a_dict() for f in busqueda.fragmentos]
                ev = evidencia.actual()
                ev.fragmentos.extend(fragmentos)
                ev.rag_backend = busqueda.backend
                resultado = {
                    "pregunta": pregunta, "motor": busqueda.backend,
                    "fragmentos": [{k: f[k] for k in ("fuente", "seccion", "pagina", "puntaje", "texto")} for f in fragmentos],
                    "nota": "La relevancia no garantiza que el fragmento contenga la respuesta: verifica el contenido.",
                }
                span.set_attribute("tool.output.results_count", len(fragmentos))
                span.set_attribute("rag.backend", busqueda.backend)
            salida = _a_json(resultado)
            estado = "error" if "error" in resultado else "success"
            span.set_attribute("tool.output.text", salida[:1200])
            span.set_attribute("tool.output.length", len(salida))
            span.set_attribute("tool.status", estado)
            evidencia.actual().tools.append(LlamadaTool(
                "buscar_politica", argumentos, estado, round((time.perf_counter() - inicio) * 1000, 2)))
            return salida

    @tool(
        name="consultar_perfil_cliente",
        description=(
            "Consulta el perfil SIMULADO de un cliente pyme por su RUC: razón social, sector, clasificación, "
            "antigüedad, fecha de última evaluación, cuotas vigentes y oferta vigente."
        ),
    )
    def consultar_perfil_cliente(
        ruc: Annotated[str, Field(description="RUC del cliente: 11 dígitos.")],
    ) -> str:
        return _ejecutar(settings, "consultar_perfil_cliente", {"ruc": ruc}, lambda: reglas.consultar_perfil(ruc))

    @tool(
        name="validar_facturas_cliente",
        description=(
            "Lista las facturas SIMULADAS emitidas por un cliente y aplica las reglas V1 a V7 de la política a una "
            "fecha de evaluación. Indica cuáles son válidas, qué reglas incumplen, qué campos tienen baja "
            "confianza (V7) y cuáles están en USD (V6)."
        ),
    )
    def validar_facturas_cliente(
        ruc: Annotated[str, Field(description="RUC del cliente emisor de las facturas: 11 dígitos.")],
        fecha_evaluacion: Annotated[str, Field(description="Fecha de evaluación, formato AAAA-MM-DD.")],
    ) -> str:
        return _ejecutar(settings, "validar_facturas_cliente", {"ruc": ruc, "fecha_evaluacion": fecha_evaluacion},
                         lambda: reglas.validar_facturas(ruc, fecha_evaluacion))

    @tool(
        name="consultar_tipo_cambio",
        description=(
            "Devuelve el tipo de cambio SIMULADO de compra y venta del USD para una fecha. Úsalo con la fecha de "
            "evaluación para convertir facturas en USD (regla V6)."
        ),
    )
    def consultar_tipo_cambio(
        fecha: Annotated[str, Field(description="Fecha del tipo de cambio, formato AAAA-MM-DD.")],
        moneda: Annotated[str, Field(description="Moneda a convertir. Solo USD.")] = "USD",
    ) -> str:
        return _ejecutar(settings, "consultar_tipo_cambio", {"fecha": fecha, "moneda": moneda},
                         lambda: reglas.consultar_tipo_cambio(fecha, moneda))

    @tool(
        name="calcular_oferta",
        description=(
            "Calcula de forma SIMULADA la oferta de un cliente según POL-CRE-PYME-022: requisitos, Pasos 1 a 5 "
            "(IMS, concentración, flujo, cuota y monto máximo) y decisión frente a la oferta vigente. Requiere "
            "aprobación del especialista, que incluye la confirmación de la regla V7. Si responde "
            "FALTA_TIPO_CAMBIO, consulta el tipo de cambio y vuelve a llamarla."
        ),
        approval_mode="always_require",
    )
    def calcular_oferta(
        ruc: Annotated[str, Field(description="RUC del cliente: 11 dígitos.")],
        fecha_evaluacion: Annotated[str, Field(description="Fecha de evaluación, formato AAAA-MM-DD.")],
        plazo_meses: Annotated[int, Field(description="Plazo en meses: 6, 12, 18, 24 o 36.")],
        tipo_cambio_usd: Annotated[
            float | None, Field(description="Tipo de cambio de compra del día de evaluación, solo si hay facturas en USD.")
        ] = None,
    ) -> str:
        argumentos = {"ruc": ruc, "fecha_evaluacion": fecha_evaluacion, "plazo_meses": plazo_meses,
                      "tipo_cambio_usd": tipo_cambio_usd}
        return _ejecutar(settings, "calcular_oferta", argumentos, lambda: reglas.calcular_oferta(
            ruc, fecha_evaluacion, plazo_meses, tipo_cambio_usd, totales_confirmados=True))

    return [buscar_politica, consultar_perfil_cliente, validar_facturas_cliente, consultar_tipo_cambio, calcular_oferta]
