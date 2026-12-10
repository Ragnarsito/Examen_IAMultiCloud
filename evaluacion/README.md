# Evaluación: Golden Set

300 casos de decisión única, 60 por categoría, en `golden_set.json`:

| Categoría | Qué prueba |
|---|---|
| `normal` | Pedido habitual o con cantidad explícita |
| `shock` | Ola de calor o feriado largo (×3), o multiplicador explícito |
| `modismos` | Español chileno: "quedé pato" (×2), "al tiro", "la mitad nomás", "no necesito na'" |
| `ambiguo` | No se sabe cuánto quiere: debe pedir aclaración y no comprar |
| `retraso` | Fábrica atrasada: lead time de 4 semanas en vez de 2 |

Cada caso trae su estado inicial (stock, backlog, en tránsito), la demanda normal y lo
esperado: si pide aclaración, el multiplicador, la cantidad que lee el mercado y la cantidad
recomendada según `tools/inventario.py`. `python -m evaluacion.generar` lo regenera igual.

## Criterios (por ejecución)

1. **Interpretación:** pide aclaración cuando corresponde y, si no, el multiplicador o la
   cantidad leída coincide. Si Gemini no respondió, cuenta como error, aunque el respaldo
   haya acertado por casualidad.
2. **Cálculo:** la cantidad recomendada está a ±2 u. o ±5% de lo esperado. En un caso
   ambiguo, lo correcto es no comprar (0).
3. **Estructura:** la salida de `decidir()` tiene todos los campos con su tipo y sin error.

## Cómo correrlo (desde la raíz)

Requiere la API privada y `servicio_gcp` con acceso a Gemini (ver `agentes/README.md`).
`decidir()` hace `POST /reset` antes de cada caso: **no apuntar a la API del stand**.

Prueba corta (5 casos, 1 corrida) contra la API en 8000:

    .\.venv\Scripts\python -m evaluacion.correr --casos 5 --corridas 1

Completa (300 × 3 = 900), con 3 APIs propias en paralelo (puertos 8100-8102):

    .\.venv\Scripts\python -m evaluacion.correr --workers 3

Se puede cortar con Ctrl+C y retomar con el mismo comando. `--desde-cero` borra lo anterior.
Con Gemini tardando de 4 a 28 s por decisión, 900 ejecuciones con 3 workers son
alrededor de 1 a 2 horas; más workers pueden chocar con el cupo de Vertex AI.

## Salida

- `resultados/ejecuciones.jsonl`: una línea por ejecución (salida completa y criterios).
- `resultados/resumen.json`: % de acierto total y por categoría, latencia promedio y p95,
  tasa de fallo de Gemini, tokens y costo estimado. Lo lee el dashboard.
  `python -m evaluacion.metricas` lo recalcula sin volver a correr.

El costo usa `CHAINTWIN_PRECIO_USD_1M_TOKENS` (0,50 por defecto, **es un supuesto**):
ajústalo al precio real del modelo antes de mostrarlo.
