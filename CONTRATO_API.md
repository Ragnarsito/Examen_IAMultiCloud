# Contrato API Fijo — ChainTwin AI

## 1. API Privada (Azure / Entorno Privado · carpeta `api/`)
- **Header obligatorio:** `X-PRIVATE-API-Key`
- **Headers opcionales de trazabilidad:** `X-Agent-Name`, `X-Cloud-Origin`

| Endpoint | Body / Params | Qué hace |
| :--- | :--- | :--- |
| `GET /health` | Sin auth | Verifica que el servicio esté activo. |
| `GET /state` | Sin body | Devuelve `week`, `sku`, `distributor {stock, backlog, pending_retailer_demand, holding_cost, backlog_cost, total_cost}`, `last_demand`, `last_order_placed`, `orders_in_transit[]`. |
| `POST /order` | `{"from_tier": "MINORISTA"\|"DISTRIBUIDOR", "to_tier": "DISTRIBUIDOR"\|"FABRICA", "sku": "HEL-CONGELADOS", "quantity": int, "lead_time_weeks": int, "notes": str}` | Registra demanda entrante del minorista (`PENDING_DISPATCH`) o compra a fábrica (`IN_TRANSIT`). |
| `POST /dispatch` | `{"sku": "HEL-CONGELADOS", "quantity": int\|null, "notes": str}` | Ejecuta despacho desde la distribuidora hacia clientes y actualiza `stock` y `backlog`. |
| `POST /step` | Sin body | Avanza 1 semana, recibe órdenes `IN_TRANSIT` que llegan y acumula costos. |
| `POST /reset` | `{"initial_week": 1, "initial_stock": 100, "initial_backlog": 0, "last_demand": 30, "clear_logs": false}` | Reinicia la base de datos de forma limpia (usado por el Golden Set). |
| `GET /logs?limit=30` | Query `limit` | Devuelve las últimas trazas registradas (`count`, `logs[]`). |

## 2. Servicio Externo B2B (GCP Cloud Run · carpeta `servicio_gcp/`)
- **Header obligatorio:** `X-GCP-API-Key` (clave independiente; GCP nunca accede a la API privada).

| Endpoint | Body | Respuesta clave |
| :--- | :--- | :--- |
| `GET /health` | Sin auth | Verifica que el servicio esté activo. |
| `POST /market/interpret` | `{"week": int, "message": str, "base_demand": int, "sku": str}` | `parsed_order {quantity, demand_multiplier, urgency, needs_clarification}` |
| `POST /factory/produce` | `{"week": int, "sku": str, "requested_qty": int, "simulate_delay": bool}` | `confirmed_qty`, `lead_time_weeks`, `status` |

