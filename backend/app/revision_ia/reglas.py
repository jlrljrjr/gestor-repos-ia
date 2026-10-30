"""Revisión por reglas: detecta problemas comunes sin usar IA externa.

Siempre se ejecuta (con o sin LLM). Sus hallazgos críticos no dependen de lo que diga el modelo.
"""

import re
from pathlib import PurePosixPath

SEVERIDADES = ("info", "advertencia", "critico")

ARCHIVOS_SENSIBLES = [
    (re.compile(r"(^|/)\.env(\.[^/]*)?$"), "Archivo de variables de entorno (.env) en el repositorio"),
    (re.compile(r"\.(pem|key|p12|pfx)$", re.I), "Archivo de llave o certificado privado"),
    (re.compile(r"(^|/)id_(rsa|ed25519|ecdsa)$"), "Llave SSH privada"),
    (re.compile(r"(^|/)credentials(\.json)?$", re.I), "Archivo de credenciales"),
]
# .env.example y similares son plantillas: no son sensibles
PLANTILLAS = re.compile(r"\.(example|sample|template|plantilla)$", re.I)

PATRONES_SECRETOS = [
    (re.compile(r"sk-ant-[A-Za-z0-9_\-]{10,}"), "Posible llave de API de Anthropic"),
    (re.compile(r"sk-[A-Za-z0-9]{20,}"), "Posible llave de API"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "Posible llave de acceso de AWS"),
    (re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}"), "Posible token de GitHub"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "Llave privada incluida en el código"),
    (
        re.compile(r"""(?i)(password|passwd|contrase(ñ|n)a|secret|api_?key|token)\s*[:=]\s*["'][^"'\s]{6,}["']"""),
        "Credencial escrita directamente en el código",
    ),
]

CARPETAS_GENERADAS = [
    (re.compile(r"(^|/)__pycache__/|\.pyc$"), "Archivos compilados de Python (__pycache__)"),
    (re.compile(r"(^|/)(\.venv|venv|node_modules)/"), "Carpeta de dependencias"),
    (re.compile(r"(^|/)datos/(vectorstore|procesados)/(?!\.gitkeep$)"), "Datos generados por el RAG (se regeneran, no se versionan)"),
    (re.compile(r"\.ipynb_checkpoints/"), "Puntos de control de notebooks"),
]

MENSAJES_GENERICOS = {
    "fix", "fixes", "update", "updates", "cambios", "cambio", "wip", "test", "prueba", "asdf",
    "commit", "arreglo", "arreglos", "changes", "misc", "varios", "temp", ".", "-", "ok",
}

LIMITE_ARCHIVOS = 25
LIMITE_LINEAS = 800
LIMITE_LINEAS_ARCHIVO = 400


def _hallazgo(severidad: str, descripcion: str, archivo: str | None = None, linea: int | None = None, tipo: str = "regla"):
    return {"severidad": severidad, "descripcion": descripcion, "archivo": archivo, "linea": linea, "origen": tipo}


def lineas_agregadas(diff: str):
    """Genera (archivo, numero_de_linea, texto) por cada línea agregada en un diff unificado."""
    archivo, numero = None, 0
    for linea in diff.splitlines():
        if linea.startswith("+++ "):
            destino = linea[4:].strip()
            archivo = None if destino == "/dev/null" else destino.removeprefix("b/")
        elif linea.startswith("@@"):
            m = re.search(r"\+(\d+)", linea)
            numero = int(m.group(1)) if m else 0
        elif linea.startswith("+") and not linea.startswith("+++"):
            yield archivo, numero, linea[1:]
            numero += 1
        elif not linea.startswith("-"):
            numero += 1


def evaluar_mensaje(mensaje: str) -> tuple[str, str]:
    """Califica el mensaje del commit: ('buena' | 'regular' | 'mala', comentario)."""
    primera = (mensaje or "").strip().splitlines()[0] if (mensaje or "").strip() else ""
    limpia = primera.lower().strip(" .!")
    if not primera:
        return "mala", "El commit no tiene mensaje."
    if limpia in MENSAJES_GENERICOS or len(primera) < 10:
        return "mala", "El mensaje es muy corto o genérico; describe qué cambió y por qué."
    if len(primera) > 72:
        return "regular", "La primera línea pasa de 72 caracteres; resume en una línea y detalla en el cuerpo."
    return "buena", "El mensaje describe el cambio de forma clara."


def revisar(commit: dict) -> dict:
    """Aplica todas las reglas a un commit (resultado de motor_git.detalle_commit)."""
    hallazgos: list[dict] = []
    archivos = commit.get("archivos", [])

    for a in archivos:
        nombre = a["archivo"]
        if a.get("estado") == "eliminado":
            continue
        if not PLANTILLAS.search(nombre):
            for patron, descripcion in ARCHIVOS_SENSIBLES:
                if patron.search(nombre):
                    hallazgos.append(_hallazgo("critico", descripcion + ". Quítalo del repositorio y agrégalo a .gitignore.", nombre))
                    break
        for patron, descripcion in CARPETAS_GENERADAS:
            if patron.search(nombre):
                hallazgos.append(_hallazgo("advertencia", descripcion + " no deberían versionarse.", nombre))
                break
        if a.get("binario"):
            hallazgos.append(_hallazgo("info", "Archivo binario agregado o modificado; verifica que sea necesario versionarlo.", nombre))
        elif a.get("agregadas", 0) > LIMITE_LINEAS_ARCHIVO:
            hallazgos.append(_hallazgo("info", f"Archivo con {a['agregadas']} líneas nuevas; considera dividir el cambio.", nombre))

    vistos = set()
    for archivo, numero, texto in lineas_agregadas(commit.get("diff", "")):
        if archivo and PLANTILLAS.search(archivo):
            continue
        for patron, descripcion in PATRONES_SECRETOS:
            if patron.search(texto):
                clave = (archivo, descripcion)
                if clave not in vistos:
                    vistos.add(clave)
                    hallazgos.append(_hallazgo("critico", descripcion + ". Muévela a config/.env.", archivo, numero))
                break
        sufijo = PurePosixPath(archivo or "").suffix
        if sufijo == ".py" and re.match(r"\s*breakpoint\(\)|\s*import pdb", texto):
            hallazgos.append(_hallazgo("advertencia", "Código de depuración (breakpoint/pdb) en el commit.", archivo, numero))
        if re.search(r"\b(TODO|FIXME|XXX)\b", texto):
            hallazgos.append(_hallazgo("info", "Pendiente marcado en el código: " + texto.strip()[:120], archivo, numero))

    stats = commit.get("estadisticas", {})
    if stats.get("archivos", 0) > LIMITE_ARCHIVOS or stats.get("agregadas", 0) + stats.get("eliminadas", 0) > LIMITE_LINEAS:
        hallazgos.append(
            _hallazgo(
                "advertencia",
                f"Commit grande ({stats.get('archivos', 0)} archivos, +{stats.get('agregadas', 0)}/-{stats.get('eliminadas', 0)}). "
                "Commits más pequeños son más fáciles de revisar.",
            )
        )

    calidad, comentario = evaluar_mensaje(commit.get("mensaje", ""))
    if calidad == "mala":
        hallazgos.append(_hallazgo("advertencia", "Mensaje de commit poco descriptivo: " + comentario))

    return {
        "hallazgos": hallazgos,
        "calidad_mensaje": calidad,
        "comentario_mensaje": comentario,
        "prioridad": prioridad_maxima(h["severidad"] for h in hallazgos),
    }


def prioridad_maxima(severidades) -> str:
    nivel = 0
    for s in severidades:
        if s in SEVERIDADES:
            nivel = max(nivel, SEVERIDADES.index(s))
    return SEVERIDADES[nivel]


def resumen_basico(commit: dict) -> str:
    """Resumen sin IA, a partir de las estadísticas del commit."""
    stats = commit.get("estadisticas", {})
    archivos = commit.get("archivos", [])
    nombres = ", ".join(a["archivo"] for a in archivos[:5])
    extra = f" y {len(archivos) - 5} más" if len(archivos) > 5 else ""
    return (
        f"{stats.get('archivos', 0)} archivo(s) cambiado(s) (+{stats.get('agregadas', 0)} / -{stats.get('eliminadas', 0)} líneas)"
        + (f": {nombres}{extra}." if nombres else ".")
    )
