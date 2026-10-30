"""Base de datos SQLite: repositorios, revisiones y notificaciones."""

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .config import config

ESQUEMA = """
CREATE TABLE IF NOT EXISTS repos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL,
    ruta TEXT NOT NULL UNIQUE,
    ultimo_commit_revisado TEXT,
    ultimo_escaneo TEXT,
    creado_en TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS revisiones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    repo_id INTEGER NOT NULL REFERENCES repos(id) ON DELETE CASCADE,
    commit_hash TEXT NOT NULL,
    autor TEXT,
    fecha_commit TEXT,
    mensaje TEXT,
    resumen TEXT,
    prioridad TEXT NOT NULL DEFAULT 'info',
    calidad_mensaje TEXT,
    comentario_mensaje TEXT,
    hallazgos TEXT NOT NULL DEFAULT '[]',
    sugerencias TEXT NOT NULL DEFAULT '[]',
    estadisticas TEXT NOT NULL DEFAULT '{}',
    proveedor TEXT,
    estado TEXT NOT NULL DEFAULT 'completada',
    error TEXT,
    creado_en TEXT NOT NULL,
    UNIQUE (repo_id, commit_hash)
);

CREATE TABLE IF NOT EXISTS notificaciones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    repo_id INTEGER REFERENCES repos(id) ON DELETE CASCADE,
    revision_id INTEGER REFERENCES revisiones(id) ON DELETE CASCADE,
    titulo TEXT NOT NULL,
    mensaje TEXT NOT NULL,
    prioridad TEXT NOT NULL DEFAULT 'info',
    leida INTEGER NOT NULL DEFAULT 0,
    creado_en TEXT NOT NULL
);
"""

_CAMPOS_JSON = ("hallazgos", "sugerencias", "estadisticas")


def ahora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _ruta_bd() -> Path:
    return config.ruta_bd


@contextmanager
def conectar(ruta: Path | None = None):
    conexion = sqlite3.connect(ruta or _ruta_bd(), timeout=10)
    conexion.row_factory = sqlite3.Row
    conexion.execute("PRAGMA foreign_keys = ON")
    try:
        yield conexion
        conexion.commit()
    finally:
        conexion.close()


def inicializar(ruta: Path | None = None) -> None:
    destino = ruta or _ruta_bd()
    destino.parent.mkdir(parents=True, exist_ok=True)
    with conectar(destino) as c:
        c.executescript(ESQUEMA)


def fila_a_dict(fila: sqlite3.Row | None) -> dict | None:
    if fila is None:
        return None
    datos = dict(fila)
    for campo in _CAMPOS_JSON:
        if campo in datos and isinstance(datos[campo], str):
            datos[campo] = json.loads(datos[campo])
    if "leida" in datos:
        datos["leida"] = bool(datos["leida"])
    return datos


def filas_a_lista(filas) -> list[dict]:
    return [fila_a_dict(f) for f in filas]
