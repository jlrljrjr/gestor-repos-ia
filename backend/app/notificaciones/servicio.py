"""Creación y consulta de notificaciones."""

from .. import db

ETIQUETAS = {"info": "Info", "advertencia": "Advertencia", "critico": "Crítico"}


def crear(conexion, *, repo_id: int | None, revision_id: int | None, titulo: str, mensaje: str, prioridad: str = "info") -> int:
    cursor = conexion.execute(
        "INSERT INTO notificaciones (repo_id, revision_id, titulo, mensaje, prioridad, creado_en) VALUES (?, ?, ?, ?, ?, ?)",
        (repo_id, revision_id, titulo, mensaje, prioridad, db.ahora()),
    )
    return cursor.lastrowid


def crear_para_revision(conexion, repo: dict, revision: dict) -> int:
    hallazgos = revision.get("hallazgos", [])
    criticos = sum(1 for h in hallazgos if h["severidad"] == "critico")
    advertencias = sum(1 for h in hallazgos if h["severidad"] == "advertencia")
    asunto = (revision.get("mensaje") or "").splitlines()[0][:80] if revision.get("mensaje") else "(sin mensaje)"
    titulo = f"[{ETIQUETAS.get(revision['prioridad'], 'Info')}] {repo['nombre']} · {revision['commit_hash'][:7]} {asunto}"

    if revision.get("estado") == "error":
        mensaje = f"La revisión con IA falló: {revision.get('error')}. Se guardaron los hallazgos de las reglas automáticas."
    else:
        partes = [revision.get("resumen") or ""]
        if criticos or advertencias:
            partes.append(f"{criticos} crítico(s), {advertencias} advertencia(s).")
        else:
            partes.append("Sin problemas importantes.")
        mensaje = " ".join(p for p in partes if p)

    return crear(
        conexion,
        repo_id=repo["id"],
        revision_id=revision["id"],
        titulo=titulo,
        mensaje=mensaje,
        prioridad=revision["prioridad"],
    )


def listar(solo_no_leidas: bool = False, limite: int = 100) -> list[dict]:
    consulta = """
        SELECT n.*, r.nombre AS repo_nombre, v.commit_hash
        FROM notificaciones n
        LEFT JOIN repos r ON r.id = n.repo_id
        LEFT JOIN revisiones v ON v.id = n.revision_id
    """
    if solo_no_leidas:
        consulta += " WHERE n.leida = 0"
    consulta += " ORDER BY n.id DESC LIMIT ?"
    with db.conectar() as c:
        return db.filas_a_lista(c.execute(consulta, (limite,)).fetchall())


def contar_no_leidas() -> int:
    with db.conectar() as c:
        return c.execute("SELECT COUNT(*) FROM notificaciones WHERE leida = 0").fetchone()[0]


def marcar_leida(notificacion_id: int) -> bool:
    with db.conectar() as c:
        return c.execute("UPDATE notificaciones SET leida = 1 WHERE id = ?", (notificacion_id,)).rowcount > 0


def marcar_todas_leidas() -> int:
    with db.conectar() as c:
        return c.execute("UPDATE notificaciones SET leida = 1 WHERE leida = 0").rowcount
