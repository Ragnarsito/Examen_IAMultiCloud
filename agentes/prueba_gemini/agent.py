import os

from google.adk.agents import Agent

root_agent = Agent(
    name="prueba_gemini",
    model=os.environ["GEMINI_MODEL"],
    instruction="Responde en una frase.",
)
