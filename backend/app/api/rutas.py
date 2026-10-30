"""Endpoints HTTP del gestor (todos bajo /api)."""

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from .. import db, motor_git, repositorios
from ..config import config
from ..notificaciones import servicio as notificaciones
from ..revision_ia.revisor import revisar_commit

router = APIRouter(prefix="/api")


class NuevoRepo(BaseModel):
    ruta: str = Field(..., min_length=1, description="Carpeta local del repositorio Git")
    nombre: str | None = None


def _repo(repo_id: int) -> dict:
    try:
        return repositorios.obtener(repo_id)
    except repositorios.RepoNoEncontrado as e:
        raise HTTPException(404, str(e)) from e


def _git(funcion, *args, **kwargs):
    try:
        return funcion(*args, **kwargs)
    except motor_git.ErrorGit as e:
        raise HTTPException(400, str(e)) from e


# ------------------------------------------------------------------ estado y panel


@router.get("/estado")
def estado():
    return {
        "proveedor_ia": config.llm_proveedor,
        "nombre_proveedor": config.nombre_proveedor,
        "modelo": config.llm_modelo or None,
        "intervalo_revision_seg": config.intervalo_revision_seg,
    }


@router.get("/panel")
def panel():
    with db.conectar() as c:
        por_prioridad = {
            f["prioridad"]: f["total"]
            for f in c.execute("SELECT prioridad, COUNT(*) AS total FROM revisiones GROUP BY prioridad").fetchall()
        }
        recientes = db.filas_a_lista(
            c.execute(
                """SELECT v.id, v.repo_id, r.nombre AS repo_nombre, v.commit_hash, v.autor, v.mensaje, v.resumen,
                          v.prioridad, v.estado, v.creado_en
                   FROM revisiones v JOIN repos r ON r.id = v.repo_id ORDER BY v.id DESC LIMIT 10"""
            ).fetchall()
        )
        total_revisiones = c.execute("SELECT COUNT(*) FROM revisiones").fetchone()[0]
    repos = repositorios.listar()
    return {
        "total_repos": len(repos),
        "total_revisiones": total_revisiones,
        "no_leidas": notificaciones.contar_no_leidas(),
        "por_prioridad": {p: por_prioridad.get(p, 0) for p in ("info", "advertencia", "critico")},
        "recientes": recientes,
        "repos": repos,
    }


# ------------------------------------------------------------------ repositorios


@router.get("/repos")
def listar_repos():
    return repositorios.listar()


@router.post("/repos", status_code=201)
def registrar_repo(datos: NuevoRepo):
    try:
        repo = repositorios.registrar(datos.ruta, datos.nombre)
    except motor_git.ErrorGit as e:
        raise HTTPException(400, str(e)) from e
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    # La primera revisión puede tardar (varias llamadas a la IA), así que corre en segundo plano
    repositorios.escanear_en_segundo_plano(repo["id"])
    return repo


@router.get("/repos/{repo_id}")
def ver_repo(repo_id: int):
    repo = _repo(repo_id)
    return {
        **repo,
        "rama_actual": _git(motor_git.rama_actual, repo["ruta"]),
        "ramas": _git(motor_git.ramas, repo["ruta"]),
    }


@router.delete("/repos/{repo_id}", status_code=204)
def eliminar_repo(repo_id: int):
    _repo(repo_id)
    repositorios.eliminar(repo_id)


@router.post("/repos/{repo_id}/escanear")
def escanear_repo(repo_id: int):
    _repo(repo_id)
    return _git(repositorios.escanear, repo_id)


@router.get("/repos/{repo_id}/commits")
def commits(repo_id: int, rama: str | None = None, limite: int = Query(50, ge=1, le=500)):
    repo = _repo(repo_id)
    lista = _git(motor_git.historial, repo["ruta"], rama, limite)
    with db.conectar() as c:
        revisiones = {
            f["commit_hash"]: dict(f)
            for f in c.execute(
                "SELECT id, commit_hash, prioridad, estado FROM revisiones WHERE repo_id = ?", (repo_id,)
            ).fetchall()
        }
    for commit in lista:
        commit["revision"] = revisiones.get(commit["hash"])
    return lista


@router.get("/repos/{repo_id}/commits/{hash_commit}")
def ver_commit(repo_id: int, hash_commit: str):
    repo = _repo(repo_id)
    commit = _git(motor_git.detalle_commit, repo["ruta"], hash_commit, config.max_caracteres_diff)
    with db.conectar() as c:
        commit["revision"] = db.fila_a_dict(
            c.execute("SELECT * FROM revisiones WHERE repo_id = ? AND commit_hash = ?", (repo_id, commit["hash"])).fetchone()
        )
    return commit


@router.post("/repos/{repo_id}/commits/{hash_commit}/revisar")
def revisar(repo_id: int, hash_commit: str):
    repo = _repo(repo_id)
    return _git(revisar_commit, repo, hash_commit)


@router.get("/repos/{repo_id}/arbol")
def arbol(repo_id: int, rama: str | None = None):
    repo = _repo(repo_id)
    return _git(motor_git.arbol, repo["ruta"], rama)


@router.get("/repos/{repo_id}/archivo")
def archivo(repo_id: int, ruta: str, rama: str | None = None):
    repo = _repo(repo_id)
    return _git(motor_git.contenido_archivo, repo["ruta"], ruta, rama)


@router.get("/repos/{repo_id}/comparar")
def comparar(repo_id: int, base: str, comparar: str):
    repo = _repo(repo_id)
    return _git(motor_git.comparar_ramas, repo["ruta"], base, comparar, config.max_caracteres_diff)


# ------------------------------------------------------------------ revisiones


@router.get("/revisiones")
def listar_revisiones(repo_id: int | None = None, prioridad: str | None = None, limite: int = Query(100, ge=1, le=500)):
    consulta = "SELECT v.*, r.nombre AS repo_nombre FROM revisiones v JOIN repos r ON r.id = v.repo_id WHERE 1=1"
    parametros: list = []
    if repo_id is not None:
        consulta += " AND v.repo_id = ?"
        parametros.append(repo_id)
    if prioridad:
        consulta += " AND v.prioridad = ?"
        parametros.append(prioridad)
    consulta += " ORDER BY v.id DESC LIMIT ?"
    parametros.append(limite)
    with db.conectar() as c:
        return db.filas_a_lista(c.execute(consulta, parametros).fetchall())


# ------------------------------------------------------------------ notificaciones


@router.get("/notificaciones")
def listar_notificaciones(no_leidas: bool = False, limite: int = Query(100, ge=1, le=500)):
    return notificaciones.listar(no_leidas, limite)


@router.post("/notificaciones/leer-todas")
def leer_todas():
    return {"marcadas": notificaciones.marcar_todas_leidas()}


@router.post("/notificaciones/{notificacion_id}/leer")
def leer(notificacion_id: int):
    if not notificaciones.marcar_leida(notificacion_id):
        raise HTTPException(404, "Notificación no encontrada")
    return {"ok": True}
