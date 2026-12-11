# Agentes de Látigo

## Quién hace qué

| Agente | Nivel | Archivo | Qué hace el modelo | Qué hace Python |
|---|---|---|---|---|
| OrchestratorAgent | 1 | `orchestrator.py` | Resume la semana | Orden de pasos, reintentos, trazas |
| DistributorAgent | 2 | `distributor.py` | Explica la decisión | Lee estado, despacha, compra |
| MarketAgent | 2 | `../servicio_gcp/agentes_gcp.py` | Interpreta el mensaje | Calcula la cantidad pedida |
| AnalyticsAgent | 3 | `analytics.py` | Ajusta demanda o lead time (acotado) | `calcular_pedido()` y política estática |
| FactoryAgent | 3 | `../servicio_gcp/agentes_gcp.py` | Redacta el aviso | Capacidad 200, plazo 2 o 4 semanas |

El flujo es fijo en código: los agentes no deciden solos a quién llamar.

## Cómo correrlo en local (tres terminales de PowerShell, desde la raíz)

API privada (usa su propio entorno, con `api/requirements.txt`):

    py -m venv .venv-api; .\.venv-api\Scripts\pip install -r api\requirements.txt
    cd api; ..\.venv-api\Scripts\python -m uvicorn main:app --port 8000

Servicio externo:

    cd servicio_gcp; ..\.venv\Scripts\python -m uvicorn main:app --port 8001 --env-file ..\.env

Una semana de la cadena:

    .\.venv\Scripts\python -m agentes.orchestrator "mandame el doble" --avanzar

Pruebas (sin modelos ni red): `.\.venv\Scripts\python -m unittest -v`

## Para el golden set

    from agentes.decidir import decidir
    resultado = decidir(caso)

El formato del caso está al inicio de `decidir.py`. `decidir` hace `/reset` con el
estado del caso, así que borra las órdenes de la API a la que apunte.

Devuelve `sku, quantity, needs_clarification, fallback_used, parsed, api_calls,
latency_ms, tokens`. `quantity` es la cantidad recomendada antes del tope de la
fábrica; lo confirmado queda en `parsed.confirmed_qty`.

## Supuestos por acordar con el equipo

- Multiplicadores sin número: ola de calor o feriado largo = 3, sin stock = 2.
- Política estática: pedir siempre la demanda normal.
- Pronóstico para la compra: 30 % la demanda de la semana y 70 % la demanda normal
  (`demanda_planificada` en `tools/inventario.py`). Proyectar un shock puntual a
  todo el plazo amplificaba el efecto látigo; el Golden Set usa la misma fórmula.
- Desviación de la demanda = 0 y lead time = 2 si el caso no los trae.
- Demanda normal de la ronda: `CHAINTWIN_BASE_DEMAND` (30).

## Sin probar o pendiente

- Azure: probado en local con `gpt-4.1-mini` en Foundry. Sin las variables
  `AZURE_*`, Analytics, Distributor y Orchestrator usan reglas fijas.
- Cloud Run: la imagen nueva no se ha construido ni desplegado. Necesita
  `GOOGLE_GENAI_USE_VERTEXAI`, `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION`,
  `GEMINI_MODEL`, la API key y una cuenta de servicio con acceso a Vertex AI.
- Gemini: en pruebas tardó de 4 a más de 20 s y hubo un rechazo por cupo.
- Un `decidir` completo (Gemini y Azure) llegó a tardar 28 s.
- `/order` y `/dispatch` no tienen `request_id`, por eso no se reintentan.
