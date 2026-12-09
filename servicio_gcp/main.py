import logging
import os
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Security
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, Field

import agentes_gcp

log = logging.getLogger("chaintwin.gcp")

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
async def interpret_market_signal(req: MarketMessageRequest):
    """
    Endpoint invocado por OrchestratorAgent (Azure).
    MarketAgent (Gemini) interpreta el mensaje; la cantidad se calcula aqui.
    Si Gemini falla responde 503 para que quien llama aplique su fallback.
    """
    try:
        lectura, tokens = await agentes_gcp.leer_mercado(req.message, req.base_demand)
    except Exception as e:
        log.warning("MarketAgent fallo: %s", type(e).__name__)
        raise HTTPException(status_code=503, detail="MarketAgent no disponible")

    if lectura.cantidad_explicita is not None and not lectura.necesita_aclaracion:
        cantidad = min(max(lectura.cantidad_explicita, 0), 10000)
        multiplicador = round(cantidad / req.base_demand, 2)
    else:
        multiplicador = min(max(lectura.multiplicador, 0.0), 10.0)
        cantidad = min(int(round(req.base_demand * multiplicador)), 10000)

    return {
        "agent": "MarketAgent",
        "cloud": "GCP-CloudRun",
        "mode": "vertex_gemini",
        "week": req.week,
        "sku": req.sku,
        "parsed_order": {
            "quantity": cantidad,
            "demand_multiplier": multiplicador,
            "urgency": lectura.urgencia,
            "needs_clarification": lectura.necesita_aclaracion,
        },
        "usage": {"total_tokens": tokens},
    }


@app.post("/factory/produce", dependencies=[Depends(verify_gcp_key)])
async def factory_produce(req: FactoryProduceRequest):
    """
    Endpoint invocado por OrchestratorAgent (Azure).
    Capacidad y plazo son reglas fijas; FactoryAgent (Gemini) solo redacta el aviso.
    """
    max_weekly_capacity = 200
    confirmed_qty = min(req.requested_qty, max_weekly_capacity)
    lead_time_weeks = 4 if req.simulate_delay else 2
    status = "DELAYED" if req.simulate_delay else "CONFIRMED"

    mode, message, tokens = "vertex_gemini", "", 0
    try:
        message, tokens = await agentes_gcp.redactar_fabrica(
            f"Pedido: {req.requested_qty}. Confirmado: {confirmed_qty}. "
            f"Plazo en semanas: {lead_time_weeks}. Estado: {status}."
        )
    except Exception as e:
        log.warning("FactoryAgent fallo: %s", type(e).__name__)
        mode = "fallback_rules"

    return {
        "agent": "FactoryAgent",
        "cloud": "GCP-CloudRun",
        "mode": mode,
        "week": req.week,
        "sku": req.sku,
        "requested_qty": req.requested_qty,
        "confirmed_qty": confirmed_qty,
        "lead_time_weeks": lead_time_weeks,
        "status": status,
        "message": message.strip(),
        "usage": {"total_tokens": tokens},
    }
