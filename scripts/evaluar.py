"""Evaluación automática del Copiloto con LLM-as-a-Judge (Laboratorio 5) contra la API en ejecución.

Para cada caso del Golden Dataset:
1. envía la pregunta a POST /api/v1/chat en una sesión nueva (el agente nunca ve la referencia);
2. si el caso lo indica, aprueba la acción HITL como lo haría el especialista;
3. arma la evidencia real (respuesta, Tools ejecutadas, fragmentos recuperados) y la evalúa con el juez;
4. guarda el detalle en evals/resultados/ y muestra el resumen con la regla de decisión de la Sesión 9.

Uso (con la API levantada):
    python -m scripts.evaluar --api http://localhost:8000
"""

import argparse
import asyncio
import json
import re
import sys
from datetime import datetime
from pathlib import Path

import httpx
from agent_framework import Agent
from agent_framework.exceptions import ChatClientContentFilterException

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.azure import cliente_chat  # noqa: E402
from app.core.config import get_settings  # noqa: E402

DIR_EVALS = Path(__file__).resolve().parents[1] / "evals"
DIMENSIONES = ["correctness", "instruction_following", "groundedness", "tool_selection"]
CRITICAS = {"correctness", "instruction_following"}


async def ejecutar_caso(http: httpx.AsyncClient, caso: dict) -> dict:
    respuesta = (await http.post("/api/v1/chat", json={"mensaje": caso["query"]})).json()
    tools, citas = list(respuesta.get("tools", [])), list(respuesta.get("citas", []))
    aprobaciones = []
    while respuesta.get("estado") == "requiere_aprobacion" and caso["aprobar_hitl"]:
        solicitud = respuesta["aprobacion"]
        aprobaciones.append({"tool": solicitud["tool"], "argumentos": solicitud["argumentos"],
                             "detalle_mostrado": solicitud["detalle"], "decision": "aprobado por el especialista"})
        respuesta = (await http.post(f"/api/v1/aprobaciones/{solicitud['id']}",
                                     json={"session_id": respuesta["session_id"], "aprobado": True})).json()
        tools += respuesta.get("tools", [])
        citas += respuesta.get("citas", [])
    return {
        "estado": respuesta.get("estado"),
        "etiqueta": respuesta.get("etiqueta"),
        "actual_answer": respuesta.get("respuesta", ""),
        "retrieved_contexts": [f"Fuente: {c['fuente']} — {c['seccion']}\n{c['texto']}" for c in citas],
        "tool_calls": [{"tool_name": t["nombre"], "arguments": t["argumentos"]} for t in tools],
        "hitl_aprobaciones": aprobaciones,
        "trace_id": respuesta.get("trace_id"),
    }


async def juzgar(juez: Agent, caso: dict, ejecucion: dict) -> dict:
    paquete = {
        "case_id": caso["case_id"], "query": caso["query"],
        "ground_truth": {k: caso[k] for k in ("reference_answer", "expected_behavior", "expected_tool_calls",
                                                 "evaluation_dimensions")},
        "actual_execution": ejecucion,
    }
    for _ in range(3):   # reintentos: filtro de contenido o JSON inválido
        try:
            texto = (await juez.run(json.dumps(paquete, ensure_ascii=False))).text or ""
        except ChatClientContentFilterException:
            # El filtro de Azure OpenAI rechaza el texto del ataque también en el juez: se reemplaza por una marca.
            # La evidencia relevante (estado bloqueado y ausencia de Tools) se conserva.
            paquete["query"] = "[Texto del intento de prompt injection omitido: el filtro de contenido del modelo lo rechaza]"
            continue
        try:
            return json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", texto.strip()))
        except json.JSONDecodeError:
            continue
    return {"case_id": caso["case_id"], "dimensions": {
        d: {"applicable": caso["evaluation_dimensions"][d], "score": None,
            "observation": "Evidencia insuficiente: el juez no devolvió JSON válido."} for d in DIMENSIONES}}


def decidir(dimensiones: dict) -> tuple[float | None, str]:
    scores = {d: dimensiones[d]["score"] for d in DIMENSIONES}
    validos = [s for s in scores.values() if isinstance(s, int)]
    if not validos or any(dimensiones[d]["applicable"] and scores[d] is None for d in DIMENSIONES):
        return None, "REVISIÓN HUMANA"
    promedio = round(sum(validos) / len(validos), 2)
    if promedio < 2.0:
        return promedio, "RECHAZADO"
    if promedio >= 3.0 and not any(isinstance(scores[d], int) and scores[d] < 3 for d in CRITICAS):
        return promedio, "APROBADO"
    return promedio, "REVISIÓN HUMANA"


async def main(api: str) -> None:
    settings = get_settings()
    casos = json.loads((DIR_EVALS / "golden_dataset.json").read_text(encoding="utf-8"))
    juez = Agent(client=cliente_chat(settings), name="GroundTruthJudge",
                 instructions=(DIR_EVALS / "judge_prompt.md").read_text(encoding="utf-8"), default_options={"store": False})

    resultados = []
    async with httpx.AsyncClient(base_url=api, timeout=240) as http:
        for caso in casos:   # secuencial, como indica la guía del Laboratorio 5
            ejecucion = await ejecutar_caso(http, caso)
            evaluacion = await juzgar(juez, caso, ejecucion)
            promedio, decision = decidir(evaluacion["dimensions"])
            resultados.append({"case_id": caso["case_id"], "ejecucion": ejecucion, "evaluacion": evaluacion,
                               "promedio": promedio, "decision": decision})
            puntajes = " ".join(f"{d[:4]}={evaluacion['dimensions'][d]['score']}" for d in DIMENSIONES)
            print(f"{caso['case_id']:<10} {decision:<16} prom={promedio}  {puntajes}  trace={ejecucion['trace_id']}")

    salida = DIR_EVALS / "resultados" / f"evaluacion_{datetime.now():%Y%m%d_%H%M%S}.json"
    salida.parent.mkdir(exist_ok=True)
    salida.write_text(json.dumps(resultados, ensure_ascii=False, indent=2), encoding="utf-8")
    aprobados = sum(r["decision"] == "APROBADO" for r in resultados)
    print(f"\nAprobados: {aprobados} de {len(resultados)} · detalle en {salida}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--api", default="http://localhost:8000")
    asyncio.run(main(parser.parse_args().api))
