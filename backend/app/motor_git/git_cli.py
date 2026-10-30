"""Operaciones de Git usando el comando `git` del sistema (solo lectura)."""

import re
import subprocess
from pathlib import Path

SEP_CAMPO = "\x1f"
SEP_REGISTRO = "\x1e"
FORMATO_LOG = SEP_CAMPO.join(["%H", "%h", "%an", "%ae", "%aI", "%s", "%P"]) + SEP_REGISTRO

_HASH = re.compile(r"^[0-9a-fA-F]{4,40}$")


class ErrorGit(Exception):
    """Error al ejecutar un comando de Git."""


def _git(ruta: str | Path, *args: str, permitir_fallo: bool = False) -> str:
    comando = ["git", "-c", "core.quotepath=off", "-C", str(ruta), *args]
    try:
        resultado = subprocess.run(
            comando,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
    except FileNotFoundError as e:
        raise ErrorGit("No se encontró el comando 'git'. Instala Git y vuelve a intentar.") from e
    except subprocess.TimeoutExpired as e:
        raise ErrorGit("El comando de Git tardó demasiado.") from e

    if resultado.returncode != 0:
        if permitir_fallo:
            return ""
        raise ErrorGit(resultado.stderr.strip() or f"git {' '.join(args)} falló")
    return resultado.stdout


def _ok(ruta: str | Path, *args: str) -> bool:
    """True si el comando de git termina sin error."""
    return subprocess.run(["git", "-C", str(ruta), *args], capture_output=True, timeout=30).returncode == 0


def validar_ref(ref: str) -> str:
    """Evita que una rama o hash se interprete como opción de git (ej. '--output')."""
    ref = (ref or "").strip()
    if not ref or ref.startswith("-") or ".." in ref or any(c in ref for c in "\n\r\x00 ~^:?*[\\"):
        raise ErrorGit(f"Referencia no válida: {ref!r}")
    return ref


def validar_hash(hash_commit: str) -> str:
    if not _HASH.match(hash_commit or ""):
        raise ErrorGit(f"Hash de commit no válido: {hash_commit!r}")
    return hash_commit


# ---------------------------------------------------------------- repositorio


def raiz_repositorio(ruta: str | Path) -> Path:
    """Devuelve la carpeta raíz del repositorio o lanza ErrorGit si no lo es."""
    ruta = Path(ruta)
    if not ruta.is_dir():
        raise ErrorGit(f"La carpeta no existe: {ruta}")
    salida = _git(ruta, "rev-parse", "--show-toplevel", permitir_fallo=True).strip()
    if not salida:
        raise ErrorGit(f"La carpeta no es un repositorio Git: {ruta}")
    return Path(salida).resolve()


def tiene_commits(ruta: str | Path) -> bool:
    return bool(_git(ruta, "rev-parse", "--verify", "--quiet", "HEAD", permitir_fallo=True).strip())


def rama_actual(ruta: str | Path) -> str | None:
    salida = _git(ruta, "symbolic-ref", "--short", "-q", "HEAD", permitir_fallo=True).strip()
    return salida or None


def ramas(ruta: str | Path) -> list[dict]:
    salida = _git(
        ruta,
        "for-each-ref",
        "refs/heads",
        f"--format=%(refname:short){SEP_CAMPO}%(objectname){SEP_CAMPO}%(committerdate:iso-strict){SEP_CAMPO}%(subject)",
    )
    actual = rama_actual(ruta)
    resultado = []
    for linea in salida.splitlines():
        nombre, hash_c, fecha, asunto = (linea.split(SEP_CAMPO) + ["", "", ""])[:4]
        resultado.append(
            {"nombre": nombre, "ultimo_commit": hash_c, "fecha": fecha, "asunto": asunto, "actual": nombre == actual}
        )
    return resultado


# ---------------------------------------------------------------- historial


def _parsear_log(salida: str) -> list[dict]:
    commits = []
    for registro in salida.split(SEP_REGISTRO):
        registro = registro.strip("\n")
        if not registro:
            continue
        hash_c, corto, autor, correo, fecha, asunto, padres = (registro.split(SEP_CAMPO) + [""] * 7)[:7]
        commits.append(
            {
                "hash": hash_c,
                "hash_corto": corto,
                "autor": autor,
                "correo": correo,
                "fecha": fecha,
                "asunto": asunto,
                "padres": padres.split() if padres else [],
            }
        )
    return commits


def historial(ruta: str | Path, rama: str | None = None, limite: int = 50) -> list[dict]:
    if not tiene_commits(ruta):
        return []
    args = ["log", f"--format={FORMATO_LOG}", f"-n{int(limite)}"]
    if rama:
        args.append(validar_ref(rama))
    args.append("--")
    return _parsear_log(_git(ruta, *args))


def commits_nuevos(ruta: str | Path, desde: str | None, limite_inicial: int = 5) -> list[str]:
    """Hashes de commits en HEAD posteriores a `desde`, del más antiguo al más nuevo.

    Si `desde` es None (repo recién registrado) devuelve los últimos `limite_inicial`.
    Si `desde` ya no existe (historial reescrito) también se usan los últimos `limite_inicial`.
    """
    if not tiene_commits(ruta):
        return []
    if desde:
        validar_hash(desde)
        if _ok(ruta, "cat-file", "-e", f"{desde}^{{commit}}") and _ok(ruta, "merge-base", "--is-ancestor", desde, "HEAD"):
            salida = _git(ruta, "rev-list", "--reverse", f"{desde}..HEAD")
            return [h for h in salida.split() if h]
    salida = _git(ruta, "rev-list", f"--max-count={int(limite_inicial)}", "HEAD")
    return list(reversed([h for h in salida.split() if h]))


# ---------------------------------------------------------------- detalle de commit


def _numstat(salida: str) -> list[dict]:
    archivos = []
    for linea in salida.splitlines():
        partes = linea.split("\t")
        if len(partes) < 3:
            continue
        agregadas, eliminadas, nombre = partes[0], partes[1], "\t".join(partes[2:])
        binario = agregadas == "-" or eliminadas == "-"
        archivos.append(
            {
                "archivo": nombre,
                "agregadas": 0 if binario else int(agregadas),
                "eliminadas": 0 if binario else int(eliminadas),
                "binario": binario,
            }
        )
    return archivos


def detalle_commit(ruta: str | Path, hash_commit: str, max_caracteres_diff: int = 60000) -> dict:
    hash_commit = validar_hash(hash_commit)
    meta = _parsear_log(_git(ruta, "show", "-s", f"--format={FORMATO_LOG}", hash_commit))
    if not meta:
        raise ErrorGit(f"No se encontró el commit {hash_commit}")
    commit = meta[0]
    commit["mensaje"] = _git(ruta, "show", "-s", "--format=%B", hash_commit).strip()

    # --root permite ver el diff del primer commit; -m no se usa para merges (muestra diff combinado vacío)
    numstat = _git(ruta, "show", "--root", "--format=", "--numstat", "--no-renames", hash_commit)
    commit["archivos"] = _numstat(numstat)
    estados = _git(ruta, "show", "--root", "--format=", "--name-status", "--no-renames", hash_commit)
    mapa_estado = {}
    for linea in estados.splitlines():
        partes = linea.split("\t")
        if len(partes) >= 2:
            mapa_estado[partes[-1]] = partes[0][0]
    for a in commit["archivos"]:
        a["estado"] = {"A": "agregado", "D": "eliminado", "M": "modificado"}.get(mapa_estado.get(a["archivo"], "M"), "modificado")

    diff = _git(ruta, "show", "--root", "--format=", "--patch", "--no-renames", "--no-color", hash_commit)
    commit["diff_truncado"] = len(diff) > max_caracteres_diff
    commit["diff"] = diff[:max_caracteres_diff]
    commit["estadisticas"] = {
        "archivos": len(commit["archivos"]),
        "agregadas": sum(a["agregadas"] for a in commit["archivos"]),
        "eliminadas": sum(a["eliminadas"] for a in commit["archivos"]),
    }
    return commit


# ---------------------------------------------------------------- archivos y comparación


def arbol(ruta: str | Path, rama: str | None = None) -> list[str]:
    if not tiene_commits(ruta):
        return []
    ref = validar_ref(rama) if rama else "HEAD"
    return [l for l in _git(ruta, "ls-tree", "-r", "--name-only", ref).splitlines() if l]


def contenido_archivo(ruta: str | Path, archivo: str, rama: str | None = None, max_bytes: int = 200_000) -> dict:
    ref = validar_ref(rama) if rama else "HEAD"
    if archivo.startswith("-") or ".." in Path(archivo).parts:
        raise ErrorGit("Ruta de archivo no válida")
    if archivo not in arbol(ruta, rama):
        raise ErrorGit(f"El archivo no existe en {ref}: {archivo}")
    texto = _git(ruta, "show", f"{ref}:{archivo}")
    return {"archivo": archivo, "ref": ref, "truncado": len(texto) > max_bytes, "contenido": texto[:max_bytes]}


def comparar_ramas(ruta: str | Path, base: str, comparar: str, max_caracteres_diff: int = 60000) -> dict:
    base, comparar = validar_ref(base), validar_ref(comparar)
    rango = f"{base}...{comparar}"
    commits = _parsear_log(_git(ruta, "log", f"--format={FORMATO_LOG}", f"{base}..{comparar}", "--"))
    archivos = _numstat(_git(ruta, "diff", "--numstat", "--no-renames", rango, "--"))
    diff = _git(ruta, "diff", "--no-color", "--no-renames", rango, "--")
    return {
        "base": base,
        "comparar": comparar,
        "commits": commits,
        "archivos": archivos,
        "diff_truncado": len(diff) > max_caracteres_diff,
        "diff": diff[:max_caracteres_diff],
    }
