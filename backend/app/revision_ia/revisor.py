"""Revisa un commit: reglas automáticas + IA (si está configurada) → guarda la revisión y notifica."""

import json
import logging

from .. import db, motor_git
from ..config import config
from ..notificaciones import servicio as notificaciones
from . import ia, reglas
from .llm import ErrorLLM

log = logging.getLogger(__name__)


def _combinar(commit: dict, resultado_reglas: dict, resultado_ia: dict | None) -> dict:
    hallazgos = list(resultado_reglas["hallazgos"])
    if resultado_ia is None:
        return {
            "resumen": reglas.resumen_basico(commit),
            "prioridad": resultado_reglas["prioridad"],
            "calidad_mensaje": resultado_reglas["calidad_mensaje"],
            "comentario_mensaje": resultado_reglas["comentario_mensaje"],
            "hallazgos": hallazgos,
            "sugerencias": [],
        }
    hallazgos += resultado_ia.get("hallazgos", [])
    return {
        "resumen": resultado_ia.get("resumen") or reglas.resumen_basico(commit),
        # La prioridad nunca baja de lo que encontraron las reglas (ej. un secreto expuesto)
        "prioridad": reglas.prioridad_maxima([resultado_reglas["prioridad"], resultado_ia.get("prioridad", "info")]),
        "calidad_mensaje": resultado_ia.get("calidad_mensaje") or resultado_reglas["calidad_mensaje"],
        "comentario_mensaje": resultado_ia.get("comentario_mensaje") or resultado_reglas["comentario_mensaje"],
        "hallazgos": hallazgos,
        "sugerencias": resultado_ia.get("sugerencias", []),
    }


def revisar_commit(repo: dict, hash_commit: str, notificar: bool = True) -> dict:
    """Revisa un commit y guarda (o reemplaza) su revisión. Devuelve la revisión guardada."""
    commit = motor_git.detalle_commit(repo["ruta"], hash_commit, config.max_caracteres_diff)
    resultado_reglas = reglas.revisar(commit)

    resultado_ia, estado, error, proveedor = None, "completada", None, "reglas"
    if ia.disponible():
        try:
            resultado_ia = ia.revisar_commit_ia(commit, resultado_reglas)
            proveedor = ia.etiqueta_proveedor()
        except ErrorLLM as e:
            log.warning("Revisión con IA falló para %s: %s", hash_commit[:7], e)
            estado, error = "error", str(e)

    final = _combinar(commit, resultado_reglas, resultado_ia)

    with db.conectar() as c:
        c.execute(
            """
            INSERT INTO revisiones (repo_id, commit_hash, autor, fecha_commit, mensaje, resumen, prioridad,
                calidad_mensaje, comentario_mensaje, hallazgos, sugerencias, estadisticas, proveedor, estado, error, creado_en)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (repo_id, commit_hash) DO UPDATE SET
                resumen = excluded.resumen, prioridad = excluded.prioridad,
                calidad_mensaje = excluded.calidad_mensaje, comentario_mensaje = excluded.comentario_mensaje,
                hallazgos = excluded.hallazgos, sugerencias = excluded.sugerencias,
                estadisticas = excluded.estadisticas, proveedor = excluded.proveedor,
                estado = excluded.estado, error = excluded.error, creado_en = excluded.creado_en
            """,
            (
                repo["id"],
                commit["hash"],
                commit["autor"],
                commit["fecha"],
                commit["mensaje"],
                final["resumen"],
                final["prioridad"],
                final["calidad_mensaje"],
                final["comentario_mensaje"],
                json.dumps(final["hallazgos"], ensure_ascii=False),
                json.dumps(final["sugerencias"], ensure_ascii=False),
                json.dumps(commit["estadisticas"]),
                proveedor,
                estado,
                error,
                db.ahora(),
            ),
        )
        revision = db.fila_a_dict(
            c.execute("SELECT * FROM revisiones WHERE repo_id = ? AND commit_hash = ?", (repo["id"], commit["hash"])).fetchone()
        )
        if notificar:
            notificaciones.crear_para_revision(c, repo, revision)
    return revision
