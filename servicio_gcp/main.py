import os
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Security
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, Field

GCP_API_KEY = os.getenv("CHAINTWIN_GCP_API_KEY", "dev-external-gcp-key-2026")
api_key_header = APIKeyHeader(name="X-GCP-API-Key", auto_error=False)

app = FastAPI(
    title="ChainTwin AI - Servicio Externo B2B (GCP Cloud Run)",
    description="Entorno externo desacoplado (MarketAgent y FactoryAgent). Sin acceso a BD privada.",
    version="1.0.0",
)


def verify_gcp_key(api_key: Optional[str] = Security(api_key_header)) -> str:
    if not api_key or api_key != GCP_API_KEY:
        raise HTTPException(
            status_code=401,
            detail="Unauthorized: Invalid or missing X-GCP-API-Key",
        )
    return api_key


class MarketMessageRequest(BaseModel):
    week: int = Field(default=1, ge=1)
    message: str = Field(..., min_length=1)
    base_demand: int = Field(default=30, ge=1)
    sku: str = Field(default="HEL-CONGELADOS")


class FactoryProduceRequest(BaseModel):
    week: int = Field(default=1, ge=1)
    sku: str = Field(default="HEL-CONGELADOS")
    requested_qty: int = Field(..., gt=0, le=10000)
    simulate_delay: bool = Field(default=False)


@app.get("/health")
def health_check():
    return {"status": "healthy", "service": "ChainTwin-GCP-External-B2B"}


@app.post("/market/interpret", dependencies=[Depends(verify_gcp_key)])
def interpret_market_signal(req: MarketMessageRequest):
    """
    Endpoint invocado por OrchestratorAgent (Azure).
    Mock determinista inicial: reemplazar por llamada a MarketAgent (Vertex AI Gemini).
    """
    text = req.message.lower()
    multiplier = 1.0
    urgency = "normal"
    needs_clarification = False

    if any(k in text for k in ("triple", "ola de calor", "35", "feriado", "18")):
        multiplier = 3.0
        urgency = "alta"
    elif any(k in text for k in ("doble", "quede pato", "quedé pato", "al tiro", "chupete")):
        multiplier = 2.0
        urgency = "alta"
    elif any(k in text for k in ("unas cuantas", "por ahi", "no se", "quizas")):
        needs_clarification = True
        urgency = "ambigua"

    estimated_qty = int(round(req.base_demand * multiplier))
    return {
        "agent": "MarketAgent",
        "cloud": "GCP-CloudRun",
        "mode": "mock_until_vertex_integration",
        "week": req.week,
        "sku": req.sku,
        "parsed_order": {
            "quantity": estimated_qty,
            "demand_multiplier": multiplier,
            "urgency": urgency,
            "needs_clarification": needs_clarification,
        },
    }


@app.post("/factory/produce", dependencies=[Depends(verify_gcp_key)])
def factory_produce(req: FactoryProduceRequest):
    """
    Endpoint invocado por OrchestratorAgent (Azure).
    Mock determinista inicial: reemplazar por llamada a FactoryAgent (Vertex AI Gemini).
    """
    max_weekly_capacity = 200
    confirmed_qty = min(req.requested_qty, max_weekly_capacity)
    lead_time_weeks = 4 if req.simulate_delay else 2
    status = "DELAYED" if req.simulate_delay else "CONFIRMED"

    return {
        "agent": "FactoryAgent",
        "cloud": "GCP-CloudRun",
        "mode": "mock_until_vertex_integration",
        "week": req.week,
        "sku": req.sku,
        "requested_qty": req.requested_qty,
        "confirmed_qty": confirmed_qty,
        "lead_time_weeks": lead_time_weeks,
        "status": status,
    }


