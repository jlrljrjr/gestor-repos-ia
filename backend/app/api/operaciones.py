"""Endpoints de flujo de trabajo: cambios locales, commit, ramas, GitHub (push/pull) y merges."""

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .. import db, repositorios
from ..config import config
from ..motor_git import ErrorGit
from ..motor_git import operaciones as ops
from ..notificaciones import servicio as notificaciones
from ..revision_ia import asistente, reglas
from ..revision_ia.llm import ErrorLLM

router = APIRouter(prefix="/api/repos/{repo_id}")


class Archivos(BaseModel):
    archivos: list[str] | None = None  # None = todos


class NuevoCommit(BaseModel):
    mensaje: str
    forzar: bool = False  # confirmar aunque las reglas encuentren problemas críticos


class Rama(BaseModel):
    nombre: str


class Remoto(BaseModel):
    nombre: str = "origin"
    url: str


class Resolucion(BaseModel):
    archivo: str
    contenido: str | None = None
    usar: str | None = None  # "nuestra" | "otra"


def _repo(repo_id: int) -> dict:
    try:
        return repositorios.obtener(repo_id)
    except repositorios.RepoNoEncontrado as e:
        raise HTTPException(404, str(e)) from e


def _ejecutar(funcion, *args, **kwargs):
    try:
        return funcion(*args, **kwargs)
    except ErrorGit as e:
        raise HTTPException(400, str(e)) from e
    except ErrorLLM as e:
        raise HTTPException(502, str(e)) from e


def _notificar(repo: dict, titulo: str, mensaje: str, prioridad: str = "info") -> None:
    with db.conectar() as c:
        notificaciones.crear(c, repo_id=repo["id"], revision_id=None, titulo=f"{repo['nombre']} · {titulo}", mensaje=mensaje, prioridad=prioridad)


def _revision_previa(ruta: str) -> dict:
    cambios = ops.diff_preparado(ruta, config.max_caracteres_diff)
    return {"cambios": cambios, "revision": reglas.revisar({**cambios, "mensaje": "Revisión previa al commit"})}


# ------------------------------------------------------------------ cambios locales y commit


@router.get("/cambios")
def cambios(repo_id: int):
    """Estado de la copia local + revisión por reglas de lo que está preparado para el commit."""
    repo = _repo(repo_id)
    estado = _ejecutar(ops.estado, repo["ruta"])
    previa = _ejecutar(_revision_previa, repo["ruta"])
    revision = previa["revision"]
    # La calidad del mensaje no aplica todavía: se quita ese hallazgo de la revisión previa
    revision["hallazgos"] = [h for h in revision["hallazgos"] if "Mensaje de commit" not in h["descripcion"]]
    revision["prioridad"] = reglas.prioridad_maxima(h["severidad"] for h in revision["hallazgos"])
    return {"estado": estado, "preparados": previa["cambios"], "revision_previa": revision, "remotos": _ejecutar(ops.remotos, repo["ruta"])}


@router.post("/preparar")
def preparar(repo_id: int, datos: Archivos):
    repo = _repo(repo_id)
    _ejecutar(ops.preparar, repo["ruta"], datos.archivos)
    return {"ok": True}


@router.post("/quitar-preparados")
def quitar_preparados(repo_id: int, datos: Archivos):
    repo = _repo(repo_id)
    _ejecutar(ops.quitar_de_preparados, repo["ruta"], datos.archivos or [])
    return {"ok": True}


@router.post("/sugerir-mensaje")
def sugerir_mensaje(repo_id: int):
    repo = _repo(repo_id)
    preparados = _ejecutar(ops.diff_preparado, repo["ruta"], config.max_caracteres_diff)
    return {"mensaje": _ejecutar(asistente.sugerir_mensaje_commit, preparados)}


@router.post("/commit")
def commit(repo_id: int, datos: NuevoCommit):
    repo = _repo(repo_id)
    previa = _ejecutar(_revision_previa, repo["ruta"])
    criticos = [h for h in previa["revision"]["hallazgos"] if h["severidad"] == "critico"]
    if criticos and not datos.forzar:
        raise HTTPException(
            409,
            {"mensaje": "La revisión encontró problemas críticos. Corrígelos o confirma que quieres hacer el commit.", "hallazgos": criticos},
        )
    hash_commit = _ejecutar(ops.hacer_commit, repo["ruta"], datos.mensaje)
    repositorios.escanear_en_segundo_plano(repo_id)  # la revisión completa con IA llega como notificación
    return {"hash": hash_commit}


# ------------------------------------------------------------------ ramas


@router.post("/ramas")
def crear_rama(repo_id: int, datos: Rama):
    repo = _repo(repo_id)
    _ejecutar(ops.crear_rama, repo["ruta"], datos.nombre)
    return {"ok": True}


@router.post("/cambiar-rama")
def cambiar_rama(repo_id: int, datos: Rama):
    repo = _repo(repo_id)
    _ejecutar(ops.cambiar_rama, repo["ruta"], datos.nombre)
    return {"ok": True}


@router.post("/eliminar-rama")
def eliminar_rama(repo_id: int, datos: Rama):
    repo = _repo(repo_id)
    _ejecutar(ops.eliminar_rama, repo["ruta"], datos.nombre)
    return {"ok": True}


# ------------------------------------------------------------------ remoto (GitHub)


@router.post("/remoto")
def configurar_remoto(repo_id: int, datos: Remoto):
    repo = _repo(repo_id)
    _ejecutar(ops.agregar_remoto, repo["ruta"], datos.nombre, datos.url)
    return {"remotos": ops.remotos(repo["ruta"])}


@router.post("/fetch")
def fetch(repo_id: int):
    repo = _repo(repo_id)
    return _ejecutar(ops.traer, repo["ruta"])


@router.post("/pull")
def pull(repo_id: int):
    repo = _repo(repo_id)
    resultado = _ejecutar(ops.actualizar, repo["ruta"])
    if resultado["conflictos"]:
        _notificar(repo, "Conflictos al traer cambios", f"{len(resultado['conflictos'])} archivo(s) en conflicto: {', '.join(resultado['conflictos'][:5])}", "advertencia")
    else:
        repositorios.escanear_en_segundo_plano(repo_id)  # revisa los commits que llegaron del remoto
    return resultado


@router.post("/push")
def push(repo_id: int):
    repo = _repo(repo_id)
    resultado = _ejecutar(ops.subir, repo["ruta"])
    rama = resultado["estado"]["rama"]
    _notificar(repo, f"Cambios subidos ({rama})", f"La rama {rama} se subió a {resultado['estado']['upstream'] or 'el remoto'}.")
    return resultado


# ------------------------------------------------------------------ merge y conflictos


@router.get("/merge/previsualizar")
def previsualizar_merge(repo_id: int, rama: str):
    repo = _repo(repo_id)
    return _ejecutar(ops.previsualizar_merge, repo["ruta"], rama)


@router.post("/merge")
def merge(repo_id: int, datos: Rama):
    repo = _repo(repo_id)
    resultado = _ejecutar(ops.fusionar, repo["ruta"], datos.nombre)
    if resultado["conflictos"]:
        _notificar(
            repo,
            f"Merge de {datos.nombre} con conflictos",
            f"{len(resultado['conflictos'])} archivo(s) por resolver: {', '.join(resultado['conflictos'][:5])}",
            "advertencia",
        )
    else:
        _notificar(repo, f"Merge de {datos.nombre} completado", "La rama se fusionó sin conflictos.")
        repositorios.escanear_en_segundo_plano(repo_id)
    return resultado


@router.get("/conflictos")
def conflictos(repo_id: int):
    repo = _repo(repo_id)
    estado = _ejecutar(ops.estado, repo["ruta"])
    return {"en_merge": estado["en_merge"], "archivos": estado["conflictos"]}


@router.get("/conflictos/detalle")
def detalle_conflicto(repo_id: int, archivo: str):
    repo = _repo(repo_id)
    return _ejecutar(ops.detalle_conflicto, repo["ruta"], archivo)


@router.post("/conflictos/sugerir")
def sugerir_resolucion(repo_id: int, datos: Resolucion):
    repo = _repo(repo_id)
    conflicto = _ejecutar(ops.detalle_conflicto, repo["ruta"], datos.archivo)
    return _ejecutar(asistente.sugerir_resolucion, conflicto)


@router.post("/conflictos/resolver")
def resolver(repo_id: int, datos: Resolucion):
    repo = _repo(repo_id)
    _ejecutar(ops.resolver_conflicto, repo["ruta"], datos.archivo, datos.contenido, datos.usar)
    return {"pendientes": ops.estado(repo["ruta"])["conflictos"]}


@router.post("/merge/cancelar")
def cancelar_merge(repo_id: int):
    repo = _repo(repo_id)
    _ejecutar(ops.cancelar_merge, repo["ruta"])
    _notificar(repo, "Merge cancelado", "Se descartó el merge y el repositorio volvió a como estaba.")
    return {"ok": True}


@router.post("/merge/completar")
def completar_merge(repo_id: int):
    repo = _repo(repo_id)
    hash_commit = _ejecutar(ops.completar_merge, repo["ruta"])
    _notificar(repo, "Merge completado", f"Conflictos resueltos. Commit de merge {hash_commit[:7]}.")
    repositorios.escanear_en_segundo_plano(repo_id)
    return {"hash": hash_commit}
