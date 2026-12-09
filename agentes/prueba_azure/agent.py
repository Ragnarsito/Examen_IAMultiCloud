import os

from google.adk.agents import Agent
from google.adk.models.lite_llm import LiteLlm

root_agent = Agent(
    name="prueba_azure",
    model=LiteLlm(model=f"azure/{os.environ['AZURE_DEPLOYMENT']}"),
    instruction="Responde en una frase.",
)
