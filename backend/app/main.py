"""Punto de entrada: API + interfaz web del gestor de repositorios con IA.

Ejecutar desde la carpeta 03_gestor_repositorios_ia:
    .venv\\Scripts\\python -m uvicorn backend.app.main:app --port 8000
"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from . import db, repositorios
from .api.operaciones import router as router_operaciones
from .api.rutas import router
from .config import RAIZ, config
from .monitor import monitor

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def ciclo_de_vida(app: FastAPI):
    db.inicializar()
    repositorios.registrar_repo_prueba()
    monitor.iniciar()
    logging.getLogger(__name__).info("Proveedor de IA: %s", config.llm_proveedor)
    yield
    monitor.detener()


app = FastAPI(title="Gestor de repositorios con IA", version="0.1.0", lifespan=ciclo_de_vida)
app.include_router(router)
app.include_router(router_operaciones)
app.mount("/", StaticFiles(directory=RAIZ / "frontend", html=True), name="frontend")
