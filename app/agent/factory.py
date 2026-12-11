"""Construcción del agente: mismo diseño de los laboratorios 2 a 6."""

from agent_framework import Agent, FunctionTool, InMemoryHistoryProvider, SummarizationStrategy
from agent_framework.openai import OpenAIChatClient

from app.agent import prompts
from app.core.config import Settings


def crear_agente(settings: Settings, cliente: OpenAIChatClient, resumidor: OpenAIChatClient,
                 tools: list[FunctionTool]) -> Agent:
    return Agent(
        client=cliente,
        name=settings.agent_name,
        instructions=prompts.cargar("system_prompt"),
        tools=tools,
        # La memoria la gestiona el framework por sesión, no la Responses API.
        default_options={"store": False},
        context_providers=[InMemoryHistoryProvider("historial", load_messages=True)],
        # Laboratorio 2: 20 interacciones literales (40 mensajes) y resumen de lo anterior.
        compaction_strategy=SummarizationStrategy(
            client=resumidor,
            target_count=settings.memory_target_messages,
            threshold=settings.memory_threshold,
            prompt=prompts.cargar("resumen_memoria"),
        ),
    )
