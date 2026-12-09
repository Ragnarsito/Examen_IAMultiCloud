"""Llamadas HTTP a la API privada y al servicio GCP, con timeouts y reintentos.

Solo el lado privado llama a GCP, nunca al reves. Cada lado usa su propia key.
"""
import os
import time
from typing import Optional

import httpx
from dotenv import load_dotenv

load_dotenv()

INTENTOS = 3
ESPERA_BASE = 0.5


class ErrorDeServicio(RuntimeError):
    """El servicio no respondio correctamente despues de los intentos permitidos."""


class Cliente:
    def __init__(self, servicio: str, url: str, header: str, key: str, timeout: float,
                 registro: list, transporte: Optional[httpx.BaseTransport] = None):
        self.servicio = servicio
        self.registro = registro
        self.http = httpx.Client(
            base_url=url,
            timeout=timeout,
            transport=transporte,
            headers={header: key, "X-Cloud-Origin": os.getenv("CHAINTWIN_CLOUD_ORIGIN", "Local")},
        )

    def llamar(self, metodo: str, ruta: str, agente: str, repetible: bool,
               json: Optional[dict] = None) -> dict:
        """repetible=False: solo se reintenta si la peticion nunca llego a salir.

        /order, /dispatch y /step no tienen request_id: repetirlos podria duplicar.
        """
        inicio = time.perf_counter()
        estado, error, intento = None, "", 0
        for intento in range(1, INTENTOS + 1):
            try:
                r = self.http.request(metodo, ruta, json=json, headers={"X-Agent-Name": agente})
                estado = r.status_code
                if r.is_success:
                    datos = r.json()
                    self._anotar(metodo, ruta, agente, estado, intento, inicio)
                    return datos
                error = f"HTTP {estado}"
                if estado < 500 or not repetible:
                    break
            except (httpx.ConnectError, httpx.ConnectTimeout) as e:
                error = type(e).__name__
            except (httpx.HTTPError, ValueError) as e:
                error = type(e).__name__
                if not repetible:
                    break
            if intento < INTENTOS:
                time.sleep(ESPERA_BASE * 2 ** (intento - 1))
        self._anotar(metodo, ruta, agente, estado, intento, inicio, error)
        raise ErrorDeServicio(f"{self.servicio} {metodo} {ruta}: {error}")

    def _anotar(self, metodo, ruta, agente, estado, intentos, inicio, error=""):
        self.registro.append({
            "service": self.servicio, "method": metodo, "path": ruta, "agent": agente,
            "status": estado, "attempts": intentos, "error": error,
            "latency_ms": round((time.perf_counter() - inicio) * 1000, 1),
        })


def api_privada(registro: list, transporte=None) -> Cliente:
    return Cliente(
        "privada", os.getenv("CHAINTWIN_PRIVATE_API_URL", "http://127.0.0.1:8000"),
        "X-PRIVATE-API-Key", os.getenv("CHAINTWIN_PRIVATE_API_KEY", "dev-private-azure-key-2026"),
        5.0, registro, transporte,
    )


def servicio_gcp(registro: list, transporte=None) -> Cliente:
    return Cliente(
        "gcp", os.getenv("CHAINTWIN_GCP_API_URL", "http://127.0.0.1:8001"),
        "X-GCP-API-Key", os.getenv("CHAINTWIN_GCP_API_KEY", "dev-external-gcp-key-2026"),
        25.0, registro, transporte,
    )
