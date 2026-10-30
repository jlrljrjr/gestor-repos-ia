"""Configuración de pruebas: base de datos temporal, sin IA externa y sin monitor."""

import os
import subprocess
import tempfile
from pathlib import Path

import pytest

_TMP = Path(tempfile.mkdtemp(prefix="gestor_pruebas_"))
os.environ["RUTA_BD"] = str(_TMP / "pruebas.db")
os.environ["LLM_PROVEEDOR"] = "ninguno"
os.environ["REPO_PRUEBA"] = ""
os.environ["INTERVALO_REVISION_SEG"] = "0"


def git(ruta, *args):
    subprocess.run(["git", "-C", str(ruta), *args], check=True, capture_output=True)


def commit(ruta, archivos: dict, mensaje: str):
    for nombre, contenido in archivos.items():
        destino = Path(ruta) / nombre
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(contenido, encoding="utf-8")
    git(ruta, "add", "-A")
    git(ruta, "commit", "-q", "-m", mensaje)


@pytest.fixture
def repo_git(tmp_path):
    """Repositorio con 3 commits: uno limpio, uno con un secreto y .env, y uno con mensaje genérico."""
    ruta = tmp_path / "repo"
    ruta.mkdir()
    git(ruta, "init", "-q", "-b", "main")
    git(ruta, "config", "user.name", "Prueba")
    git(ruta, "config", "user.email", "prueba@example.com")
    git(ruta, "config", "commit.gpgsign", "false")
    commit(ruta, {"README.md": "# Proyecto\n", "app.py": "def sumar(a, b):\n    return a + b\n"}, "Agrega README y función sumar")
    commit(
        ruta,
        {".env": "LLM_API_KEY=abc\n", "config.py": 'API_KEY = "sk-ant-api03-ABCDEFGHIJKLMNOP"\n'},
        "Configura la conexión con el modelo",
    )
    commit(ruta, {"app.py": "def sumar(a, b):\n    # TODO validar tipos\n    return a + b\n"}, "fix")
    return ruta
