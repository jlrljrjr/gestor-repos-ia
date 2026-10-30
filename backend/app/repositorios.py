"""Registro de repositorios y escaneo de commits nuevos."""

import logging
import threading
from pathlib import Path

from . import db, motor_git
from .config import config
from .notificaciones import servicio as notificaciones
from .revision_ia.revisor import revisar_commit

log = logging.getLogger(__name__)

# Un candado por repositorio evita que el monitor y un clic del usuario lo escaneen a la vez
_candados: dict[int, threading.Lock] = {}
_candado_global = threading.Lock()


class RepoNoEncontrado(Exception):
    pass


def _candado(repo_id: int) -> threading.Lock:
    with _candado_global:
        return _candados.setdefault(repo_id, threading.Lock())


def listar() -> list[dict]:
    with db.conectar() as c:
        filas = c.execute(
            """
            SELECT r.*,
                (SELECT COUNT(*) FROM revisiones v WHERE v.repo_id = r.id) AS total_revisiones,
                (SELECT COUNT(*) FROM notificaciones n WHERE n.repo_id = r.id AND n.leida = 0) AS no_leidas,
                (SELECT prioridad FROM revisiones v WHERE v.repo_id = r.id ORDER BY v.id DESC LIMIT 1) AS ultima_prioridad
            FROM repos r ORDER BY r.nombre
            """
        ).fetchall()
    repos = db.filas_a_lista(filas)
    for r in repos:
        r["disponible"] = Path(r["ruta"]).is_dir()
    return repos


def obtener(repo_id: int) -> dict:
    with db.conectar() as c:
        repo = db.fila_a_dict(c.execute("SELECT * FROM repos WHERE id = ?", (repo_id,)).fetchone())
    if repo is None:
        raise RepoNoEncontrado(f"No existe el repositorio {repo_id}")
    return repo


def registrar(ruta: str, nombre: str | None = None) -> dict:
    raiz = motor_git.raiz_repositorio(Path(ruta).expanduser())
    with db.conectar() as c:
        existente = c.execute("SELECT id FROM repos WHERE ruta = ?", (str(raiz),)).fetchone()
        if existente:
            raise ValueError("Ese repositorio ya está registrado.")
        cursor = c.execute(
            "INSERT INTO repos (nombre, ruta, creado_en) VALUES (?, ?, ?)",
            ((nombre or "").strip() or raiz.name, str(raiz), db.ahora()),
        )
        repo_id = cursor.lastrowid
        notificaciones.crear(
            c,
            repo_id=repo_id,
            revision_id=None,
            titulo=f"Repositorio registrado: {(nombre or '').strip() or raiz.name}",
            mensaje=f"Se revisarán los últimos {config.commits_al_registrar} commits y después cada commit nuevo.",
        )
    return obtener(repo_id)


def eliminar(repo_id: int) -> None:
    """Quita el repositorio del gestor. No toca los archivos del repositorio."""
    obtener(repo_id)
    with db.conectar() as c:
        c.execute("DELETE FROM repos WHERE id = ?", (repo_id,))


def escanear(repo_id: int) -> dict:
    """Revisa los commits nuevos de un repositorio. Devuelve cuántos se revisaron."""
    repo = obtener(repo_id)
    candado = _candado(repo_id)
    if not candado.acquire(blocking=False):
        return {"repo_id": repo_id, "revisados": 0, "en_proceso": True}
    try:
        pendientes = motor_git.commits_nuevos(repo["ruta"], repo["ultimo_commit_revisado"], config.commits_al_registrar)
        revisados = []
        for hash_commit in pendientes:
            with db.conectar() as c:
                ya = c.execute(
                    "SELECT 1 FROM revisiones WHERE repo_id = ? AND commit_hash = ?", (repo_id, hash_commit)
                ).fetchone()
            if not ya:
                revision = revisar_commit(repo, hash_commit)
                revisados.append({"hash": hash_commit, "prioridad": revision["prioridad"]})
            with db.conectar() as c:
                c.execute("UPDATE repos SET ultimo_commit_revisado = ? WHERE id = ?", (hash_commit, repo_id))
        with db.conectar() as c:
            c.execute("UPDATE repos SET ultimo_escaneo = ? WHERE id = ?", (db.ahora(), repo_id))
        return {"repo_id": repo_id, "revisados": len(revisados), "commits": revisados, "en_proceso": False}
    finally:
        candado.release()


def _escanear_sin_fallar(repo_id: int) -> None:
    try:
        escanear(repo_id)
    except RepoNoEncontrado:
        pass  # se quitó del gestor mientras se revisaba
    except Exception:
        log.exception("Error al escanear el repositorio %s", repo_id)


def escanear_en_segundo_plano(repo_id: int) -> None:
    threading.Thread(target=_escanear_sin_fallar, args=(repo_id,), daemon=True).start()


def escanear_todos() -> None:
    for repo in listar():
        if repo["disponible"]:
            _escanear_sin_fallar(repo["id"])  # un repo con problemas no detiene a los demás


def registrar_repo_prueba() -> None:
    """Registra el proyecto 02 como repositorio de prueba si no hay ninguno registrado."""
    if not config.repo_prueba or listar():
        return
    try:
        registrar(str(config.repo_prueba), "RAG-Académico")
        log.info("Repositorio de prueba registrado: %s", config.repo_prueba)
    except (motor_git.ErrorGit, ValueError) as e:
        log.info("No se registró el repositorio de prueba: %s", e)
