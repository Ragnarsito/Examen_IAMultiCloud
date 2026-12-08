import os
import sqlite3
import threading
import time
from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import Body, Depends, FastAPI, HTTPException, Request, Security
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, Field

PRIVATE_API_KEY = os.getenv("CHAINTWIN_PRIVATE_API_KEY", "dev-private-azure-key-2026")
DB_PATH = os.getenv("CHAINTWIN_DB_PATH", "chaintwin.db")

HOLDING_COST_PER_UNIT = 1.0
BACKLOG_COST_PER_UNIT = 3.0
DEFAULT_LEAD_TIME_WEEKS = 2

db_lock = threading.Lock()
api_key_header = APIKeyHeader(name="X-PRIVATE-API-Key", auto_error=False)

app = FastAPI(
    title="ChainTwin AI - API Privada de Distribuidora",
    description="API REST transaccional privada (Azure / Disco local con SQLite WAL + BEGIN IMMEDIATE).",
    version="2.0.0",
)


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    return conn


def init_db() -> None:
    with db_lock:
        conn = get_connection()
        try:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS simulation_state (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    week INTEGER NOT NULL,
                    sku TEXT NOT NULL,
                    distributor_stock INTEGER NOT NULL,
                    distributor_backlog INTEGER NOT NULL,
                    pending_retailer_demand INTEGER NOT NULL,
                    cumulative_holding_cost REAL NOT NULL,
                    cumulative_backlog_cost REAL NOT NULL,
                    last_demand INTEGER NOT NULL,
                    last_order_placed INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS orders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    week_created INTEGER NOT NULL,
                    arrival_week INTEGER NOT NULL,
                    from_tier TEXT NOT NULL,
                    to_tier TEXT NOT NULL,
                    sku TEXT NOT NULL,
                    requested_qty INTEGER NOT NULL,
                    dispatched_qty INTEGER NOT NULL,
                    backlogged_qty INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    notes TEXT
                );

                CREATE TABLE IF NOT EXISTS dispatches (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    week INTEGER NOT NULL,
                    sku TEXT NOT NULL,
                    total_required INTEGER NOT NULL,
                    dispatched_qty INTEGER NOT NULL,
                    remaining_backlog INTEGER NOT NULL,
                    remaining_stock INTEGER NOT NULL,
                    notes TEXT
                );

                CREATE TABLE IF NOT EXISTS api_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    caller_agent TEXT NOT NULL,
                    cloud_origin TEXT NOT NULL,
                    endpoint TEXT NOT NULL,
                    method TEXT NOT NULL,
                    status_code INTEGER NOT NULL,
                    latency_ms REAL NOT NULL,
                    detail TEXT
                );
                """
            )
            conn.execute("BEGIN IMMEDIATE;")
            cur = conn.execute("SELECT COUNT(*) AS cnt FROM simulation_state;")
            if cur.fetchone()["cnt"] == 0:
                conn.execute(
                    """
                    INSERT INTO simulation_state (
                        id, week, sku, distributor_stock, distributor_backlog,
                        pending_retailer_demand, cumulative_holding_cost,
                        cumulative_backlog_cost, last_demand, last_order_placed
                    ) VALUES (1, 1, 'HEL-CONGELADOS', 100, 0, 0, 0.0, 0.0, 30, 30);
                    """
                )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


init_db()


def verify_private_key(api_key: Optional[str] = Security(api_key_header)) -> str:
    if not api_key or api_key != PRIVATE_API_KEY:
        raise HTTPException(
            status_code=401,
            detail="Unauthorized: Invalid or missing X-PRIVATE-API-Key",
        )
    return api_key


@app.middleware("http")
async def audit_log_middleware(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    latency_ms = round((time.perf_counter() - start) * 1000, 2)

    if request.url.path not in ("/docs", "/openapi.json", "/redoc"):
        caller = request.headers.get("X-Agent-Name", "UnknownClient")
        origin = request.headers.get("X-Cloud-Origin", "Azure-Private")
        try:
            with db_lock:
                conn = get_connection()
                conn.execute(
                    """
                    INSERT INTO api_logs (
                        timestamp, caller_agent, cloud_origin, endpoint,
                        method, status_code, latency_ms, detail
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        datetime.now(timezone.utc).isoformat(),
                        caller,
                        origin,
                        request.url.path,
                        request.method,
                        response.status_code,
                        latency_ms,
                        f"HTTP {response.status_code}",
                    ),
                )
                conn.commit()
                conn.close()
        except Exception:
            pass
    return response


class OrderRequest(BaseModel):
    from_tier: Literal["MINORISTA", "DISTRIBUIDOR"]
    to_tier: Literal["DISTRIBUIDOR", "FABRICA"]
    sku: str = Field(default="HEL-CONGELADOS")
    quantity: int = Field(..., gt=0, le=10000)
    lead_time_weeks: int = Field(default=DEFAULT_LEAD_TIME_WEEKS, ge=1, le=8)
    notes: Optional[str] = Field(default="")


class DispatchRequest(BaseModel):
    sku: str = Field(default="HEL-CONGELADOS")
    quantity: Optional[int] = Field(
        default=None,
        ge=0,
        le=10000,
        description="Cantidad a despachar. Si se omite, despacha el maximo posible segun stock disponible.",
    )
    notes: Optional[str] = Field(default="")


class ResetRequest(BaseModel):
    initial_week: int = Field(default=1, ge=1)
    initial_stock: int = Field(default=100, ge=0)
    initial_backlog: int = Field(default=0, ge=0)
    last_demand: int = Field(default=30, ge=0)
    clear_logs: bool = Field(default=False)


@app.get("/health")
def health_check():
    return {"status": "healthy", "service": "ChainTwin-Private-API"}


@app.get("/state", dependencies=[Depends(verify_private_key)])
def get_state():
    conn = get_connection()
    try:
        state = dict(conn.execute("SELECT * FROM simulation_state WHERE id = 1;").fetchone())
        in_transit = [
            dict(row)
            for row in conn.execute(
                "SELECT * FROM orders WHERE status = 'IN_TRANSIT' ORDER BY arrival_week ASC;"
            ).fetchall()
        ]
        total_cost = round(
            state["cumulative_holding_cost"] + state["cumulative_backlog_cost"], 2
        )
        return {
            "week": state["week"],
            "sku": state["sku"],
            "distributor": {
                "stock": state["distributor_stock"],
                "backlog": state["distributor_backlog"],
                "pending_retailer_demand": state["pending_retailer_demand"],
                "holding_cost": round(state["cumulative_holding_cost"], 2),
                "backlog_cost": round(state["cumulative_backlog_cost"], 2),
                "total_cost": total_cost,
            },
            "last_demand": state["last_demand"],
            "last_order_placed": state["last_order_placed"],
            "orders_in_transit": in_transit,
        }
    finally:
        conn.close()


@app.post("/order", dependencies=[Depends(verify_private_key)])
def create_order(order: OrderRequest):
    """Registra una orden entrante de minorista (pendiente de despacho) o una compra a fabrica."""
    with db_lock:
        conn = get_connection()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            state = dict(conn.execute("SELECT * FROM simulation_state WHERE id = 1;").fetchone())
            week = state["week"]

            if order.from_tier == "MINORISTA" and order.to_tier == "DISTRIBUIDOR":
                new_pending = state["pending_retailer_demand"] + order.quantity
                cur = conn.execute(
                    """
                    INSERT INTO orders (
                        week_created, arrival_week, from_tier, to_tier, sku,
                        requested_qty, dispatched_qty, backlogged_qty, status, notes
                    ) VALUES (?, ?, ?, ?, ?, ?, 0, 0, 'PENDING_DISPATCH', ?);
                    """,
                    (
                        week,
                        week,
                        order.from_tier,
                        order.to_tier,
                        order.sku,
                        order.quantity,
                        order.notes,
                    ),
                )
                conn.execute(
                    """
                    UPDATE simulation_state
                    SET pending_retailer_demand = ?,
                        last_demand = ?
                    WHERE id = 1;
                    """,
                    (new_pending, order.quantity),
                )
                conn.commit()
                return {
                    "status": "registered_pending_dispatch",
                    "order_id": cur.lastrowid,
                    "week": week,
                    "requested_qty": order.quantity,
                    "total_pending_demand": new_pending,
                }

            elif order.from_tier == "DISTRIBUIDOR" and order.to_tier == "FABRICA":
                arrival_week = week + order.lead_time_weeks
                cur = conn.execute(
                    """
                    INSERT INTO orders (
                        week_created, arrival_week, from_tier, to_tier, sku,
                        requested_qty, dispatched_qty, backlogged_qty, status, notes
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, 'IN_TRANSIT', ?);
                    """,
                    (
                        week,
                        arrival_week,
                        order.from_tier,
                        order.to_tier,
                        order.sku,
                        order.quantity,
                        order.quantity,
                        order.notes,
                    ),
                )
                conn.execute(
                    "UPDATE simulation_state SET last_order_placed = ? WHERE id = 1;",
                    (order.quantity,),
                )
                conn.commit()
                return {
                    "status": "ordered_from_factory",
                    "order_id": cur.lastrowid,
                    "week_created": week,
                    "arrival_week": arrival_week,
                    "ordered_qty": order.quantity,
                }

            else:
                conn.rollback()
                raise HTTPException(
                    status_code=400,
                    detail="Invalid tier flow. Use MINORISTA->DISTRIBUIDOR or DISTRIBUIDOR->FABRICA.",
                )
        except HTTPException:
            raise
        except Exception as e:
            conn.rollback()
            raise HTTPException(status_code=500, detail=str(e))
        finally:
            conn.close()


@app.post("/dispatch", dependencies=[Depends(verify_private_key)])
def execute_dispatch(payload: DispatchRequest = Body(default=DispatchRequest())):
    """Ejecutado por DistributorAgent para despachar stock hacia clientes y actualizar backlog."""
    with db_lock:
        conn = get_connection()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            state = dict(conn.execute("SELECT * FROM simulation_state WHERE id = 1;").fetchone())
            week = state["week"]
            available = state["distributor_stock"]
            total_required = state["pending_retailer_demand"] + state["distributor_backlog"]

            max_possible = min(available, total_required)
            if payload.quantity is None:
                dispatched = max_possible
            else:
                dispatched = min(payload.quantity, max_possible)

            new_stock = available - dispatched
            new_backlog = total_required - dispatched

            cur = conn.execute(
                """
                INSERT INTO dispatches (
                    week, sku, total_required, dispatched_qty,
                    remaining_backlog, remaining_stock, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    week,
                    payload.sku,
                    total_required,
                    dispatched,
                    new_backlog,
                    new_stock,
                    payload.notes,
                ),
            )
            conn.execute(
                """
                UPDATE orders
                SET status = CASE WHEN ? = 0 THEN 'DISPATCHED' ELSE 'PARTIAL_BACKLOG' END,
                    dispatched_qty = ?,
                    backlogged_qty = ?
                WHERE status = 'PENDING_DISPATCH';
                """,
                (new_backlog, dispatched, new_backlog),
            )
            conn.execute(
                """
                UPDATE simulation_state
                SET distributor_stock = ?,
                    distributor_backlog = ?,
                    pending_retailer_demand = 0
                WHERE id = 1;
                """,
                (new_stock, new_backlog),
            )
            conn.commit()
            return {
                "status": "dispatch_ok",
                "dispatch_id": cur.lastrowid,
                "week": week,
                "total_required": total_required,
                "dispatched_qty": dispatched,
                "remaining_backlog": new_backlog,
                "remaining_stock": new_stock,
            }
        except Exception as e:
            conn.rollback()
            raise HTTPException(status_code=500, detail=str(e))
        finally:
            conn.close()


@app.post("/step", dependencies=[Depends(verify_private_key)])
def advance_week():
    """Avanza una semana: recibe envios de fabrica en transito y acumula costos semanales."""
    with db_lock:
        conn = get_connection()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            state = dict(conn.execute("SELECT * FROM simulation_state WHERE id = 1;").fetchone())
            next_week = state["week"] + 1

            carried_backlog = state["distributor_backlog"] + state["pending_retailer_demand"]

            arriving = conn.execute(
                "SELECT id, dispatched_qty FROM orders WHERE status = 'IN_TRANSIT' AND arrival_week <= ?;",
                (next_week,),
            ).fetchall()

            received_units = sum(row["dispatched_qty"] for row in arriving)
            if arriving:
                conn.execute(
                    "UPDATE orders SET status = 'DELIVERED' WHERE status = 'IN_TRANSIT' AND arrival_week <= ?;",
                    (next_week,),
                )

            new_stock = state["distributor_stock"] + received_units
            new_backlog = carried_backlog

            week_holding_cost = new_stock * HOLDING_COST_PER_UNIT
            week_backlog_cost = new_backlog * BACKLOG_COST_PER_UNIT
            total_holding = state["cumulative_holding_cost"] + week_holding_cost
            total_backlog = state["cumulative_backlog_cost"] + week_backlog_cost

            conn.execute(
                """
                UPDATE simulation_state
                SET week = ?,
                    distributor_stock = ?,
                    distributor_backlog = ?,
                    pending_retailer_demand = 0,
                    cumulative_holding_cost = ?,
                    cumulative_backlog_cost = ?
                WHERE id = 1;
                """,
                (next_week, new_stock, new_backlog, total_holding, total_backlog),
            )
            conn.commit()
            return {
                "status": "step_ok",
                "week": next_week,
                "received_units": received_units,
                "stock": new_stock,
                "backlog": new_backlog,
                "week_cost": round(week_holding_cost + week_backlog_cost, 2),
                "total_chain_cost": round(total_holding + total_backlog, 2),
            }
        except Exception as e:
            conn.rollback()
            raise HTTPException(status_code=500, detail=str(e))
        finally:
            conn.close()


@app.post("/reset", dependencies=[Depends(verify_private_key)])
def reset_simulation(payload: ResetRequest = Body(default=ResetRequest())):
    """Reinicia la BD de forma limpia entre corridas o casos del Golden Set."""
    with db_lock:
        conn = get_connection()
        try:
            conn.execute("BEGIN IMMEDIATE;")
            conn.execute("DELETE FROM orders;")
            conn.execute("DELETE FROM dispatches;")
            if payload.clear_logs:
                conn.execute("DELETE FROM api_logs;")
            conn.execute(
                """
                UPDATE simulation_state
                SET week = ?,
                    distributor_stock = ?,
                    distributor_backlog = ?,
                    pending_retailer_demand = 0,
                    cumulative_holding_cost = 0.0,
                    cumulative_backlog_cost = 0.0,
                    last_demand = ?,
                    last_order_placed = ?
                WHERE id = 1;
                """,
                (
                    payload.initial_week,
                    payload.initial_stock,
                    payload.initial_backlog,
                    payload.last_demand,
                    payload.last_demand,
                ),
            )
            conn.commit()
            return {
                "status": "reset_ok",
                "week": payload.initial_week,
                "initial_stock": payload.initial_stock,
                "initial_backlog": payload.initial_backlog,
            }
        except Exception as e:
            conn.rollback()
            raise HTTPException(status_code=500, detail=str(e))
        finally:
            conn.close()


@app.get("/logs", dependencies=[Depends(verify_private_key)])
def get_logs(limit: int = 30):
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM api_logs ORDER BY id DESC LIMIT ?;", (limit,)
        ).fetchall()
        return {"count": len(rows), "logs": [dict(r) for r in rows]}
    finally:
        conn.close()


