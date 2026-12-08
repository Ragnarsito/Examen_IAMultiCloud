"""Conexion de los agentes privados con Azure AI Foundry via LiteLLM."""
import asyncio
import os
from typing import Optional

from dotenv import load_dotenv
from google.adk.agents import Agent
from google.adk.models.lite_llm import LiteLlm
from google.adk.runners import InMemoryRunner
from google.genai import types

load_dotenv()

VARIABLES_AZURE = ("AZURE_API_KEY", "AZURE_API_BASE", "AZURE_API_VERSION", "AZURE_DEPLOYMENT")
TIMEOUT_SEGUNDOS = float(os.getenv("CHAINTWIN_AZURE_TIMEOUT", "20"))


class ModeloNoDisponible(RuntimeError):
    """Azure no esta configurado, no respondio a tiempo o respondio mal."""


def azure_configurado() -> bool:
    return all(os.getenv(v) for v in VARIABLES_AZURE)


async def _ejecutar(agente: Agent, texto: str) -> tuple[str, int]:
    runner = InMemoryRunner(agent=agente, app_name="chaintwin")
    sesion = await runner.session_service.create_session(app_name="chaintwin", user_id="privado")
    respuesta, tokens = "", 0
    mensaje = types.Content(role="user", parts=[types.Part(text=texto)])
    async for evento in runner.run_async(
        user_id="privado", session_id=sesion.id, new_message=mensaje
    ):
        if evento.usage_metadata:
            tokens += evento.usage_metadata.total_token_count or 0
        if evento.is_final_response() and evento.content and evento.content.parts:
            respuesta = "".join(p.text or "" for p in evento.content.parts if not p.thought)
    return respuesta, tokens


def preguntar(
    nombre: str, instruccion: str, texto: str, esquema: Optional[type] = None
) -> tuple[str, int]:
    """Crea el agente ADK, le hace una pregunta y devuelve (respuesta, tokens)."""
    if not azure_configurado():
        raise ModeloNoDisponible("Faltan las variables AZURE_* en .env")
    extra = {"output_schema": esquema} if esquema else {}
    agente = Agent(
        name=nombre,
        model=LiteLlm(model=f"azure/{os.environ['AZURE_DEPLOYMENT']}"),
        instruction=instruccion,
        **extra,
    )
    try:
        respuesta, tokens = asyncio.run(
            asyncio.wait_for(_ejecutar(agente, texto), TIMEOUT_SEGUNDOS)
        )
    except Exception as e:
        raise ModeloNoDisponible(f"{nombre}: {type(e).__name__}") from e
    if not respuesta.strip():
        raise ModeloNoDisponible(f"{nombre}: respuesta vacia")
    return respuesta, tokens
