"""Corre el Golden Set contra los agentes reales: 300 casos x 3 corridas = 900 ejecuciones.

Cada caso llama a decidir(caso), que parte con POST /reset en la API privada
(estado limpio, borra las ordenes). Por eso NO apuntar a la API del stand.

Uso (desde la raiz, con servicio_gcp corriendo en 8001 con acceso a Gemini):
  Prueba corta, contra la API ya levantada en 8000:
    .\\.venv\\Scripts\\python -m evaluacion.correr --casos 5 --corridas 1
  Corrida completa con 3 APIs propias en paralelo (puertos 8100-8102, BD temporales):
    .\\.venv\\Scripts\\python -m evaluacion.correr --workers 3

Se puede cortar y retomar: las ejecuciones ya guardadas en resultados/ejecuciones.jsonl
se saltan. --desde-cero borra lo anterior.
"""
import argparse
import json
import multiprocessing as mp
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx

from evaluacion.generar import ARCHIVO as GOLDEN
from evaluacion.metricas import RESULTADOS, evaluar, leer_ejecuciones, resumir

RAIZ = Path(__file__).resolve().parent.parent
EJECUCIONES = RESULTADOS / "ejecuciones.jsonl"


def _iniciar_worker(cola) -> None:
    puerto = cola.get()
    if puerto:
        os.environ["CHAINTWIN_PRIVATE_API_URL"] = f"http://127.0.0.1:{puerto}"


def _ejecutar(tarea: tuple) -> dict:
    corrida, item = tarea
    from agentes.decidir import decidir  # despues de fijar la URL del worker
    try:
        salida = decidir(item["caso"])
    except Exception as e:  # una caida no debe perder las demas ejecuciones
        salida = {"error_inesperado": f"{type(e).__name__}: {e}"}
    return {"corrida": corrida, "id": item["id"], "categoria": item["categoria"],
            "salida": salida, "criterios": evaluar(item, salida)}


def _levantar_apis(n: int, puerto_base: int, python_api: str) -> list:
    tmp = RESULTADOS / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    procesos = []
    for i in range(n):
        puerto = puerto_base + i
        env = {**os.environ, "CHAINTWIN_DB_PATH": str(tmp / f"api_{puerto}.db")}
        procesos.append(subprocess.Popen(
            [python_api, "-m", "uvicorn", "main:app", "--port", str(puerto), "--log-level", "warning"],
            cwd=RAIZ / "api", env=env))
    for i in range(n):
        url = f"http://127.0.0.1:{puerto_base + i}/health"
        for _ in range(60):
            try:
                if httpx.get(url, timeout=1).is_success:
                    break
            except httpx.HTTPError:
                time.sleep(0.5)
        else:
            raise RuntimeError(f"La API en {url} no respondio")
    return procesos


def main() -> None:
    p = argparse.ArgumentParser(description="Corre el Golden Set de ChainTwin")
    p.add_argument("--corridas", type=int, default=3)
    p.add_argument("--casos", type=int, default=0, help="limitar a los primeros N casos (0 = todos)")
    p.add_argument("--categoria", help="solo una categoria")
    p.add_argument("--workers", type=int, default=1,
                   help="1 usa la API de CHAINTWIN_PRIVATE_API_URL; >1 levanta una API propia por worker")
    p.add_argument("--puerto-base", type=int, default=8100)
    p.add_argument("--desde-cero", action="store_true")
    a = p.parse_args()

    items = json.loads(GOLDEN.read_text(encoding="utf-8"))
    if a.categoria:
        items = [x for x in items if x["categoria"] == a.categoria]
    if a.casos:
        items = items[:a.casos]

    RESULTADOS.mkdir(exist_ok=True)
    if a.desde_cero and EJECUCIONES.exists():
        EJECUCIONES.unlink()
    hechas = {(e["corrida"], e["id"]) for e in leer_ejecuciones(EJECUCIONES)}
    tareas = [(r, x) for r in range(1, a.corridas + 1) for x in items if (r, x["id"]) not in hechas]
    print(f"{len(tareas)} ejecuciones pendientes ({len(hechas)} ya guardadas)")

    procesos = []
    if a.workers > 1:
        python_api = RAIZ / ".venv-api" / "Scripts" / "python.exe"
        procesos = _levantar_apis(a.workers, a.puerto_base,
                                  str(python_api) if python_api.exists() else sys.executable)
    cola = mp.Queue()
    for i in range(a.workers):
        cola.put(a.puerto_base + i if a.workers > 1 else None)

    inicio = time.time()
    try:
        with mp.Pool(a.workers, initializer=_iniciar_worker, initargs=(cola,)) as pool, \
                EJECUCIONES.open("a", encoding="utf-8") as f:
            for n, ej in enumerate(pool.imap_unordered(_ejecutar, tareas), 1):
                f.write(json.dumps(ej, ensure_ascii=False) + "\n")
                f.flush()
                ok = "OK " if ej["criterios"]["todos"] else "MAL"
                print(f"[{n}/{len(tareas)}] {ok} corrida {ej['corrida']} {ej['id']} "
                      f"q={ej['salida'].get('quantity')} {ej['salida'].get('latency_ms', 0):.0f} ms",
                      flush=True)
    finally:
        for proc in procesos:
            proc.terminate()

    resumen = resumir(leer_ejecuciones(EJECUCIONES))
    (RESULTADOS / "resumen.json").write_text(json.dumps(resumen, ensure_ascii=False, indent=2),
                                             encoding="utf-8")
    print(f"Listo en {time.time() - inicio:.0f} s")
    print(json.dumps(resumen, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
