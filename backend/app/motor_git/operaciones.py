"""Operaciones de Git que modifican el repositorio: commits, ramas, remotos, push/pull, merge y conflictos.

Reglas de seguridad:
- Nunca se usa --force ni se reescribe historial.
- Eliminar ramas solo con `git branch -d` (Git se niega si la rama no está fusionada).
- Los archivos solo se escriben al resolver conflictos, y solo si están en conflicto.
"""

import os
import re
import shutil
import subprocess
from pathlib import Path

from .git_cli import ErrorGit, _git, _numstat, raiz_repositorio, tiene_commits, validar_ref

_NOMBRE_RAMA = re.compile(r"^(?!-)(?!.*\.\.)(?!.*//)(?!.*\.lock$)[A-Za-z0-9._/\-]+(?<![./])$")
_NOMBRE_REMOTO = re.compile(r"^[A-Za-z0-9._\-]+$")
_URL_REMOTO = re.compile(r"^(https://[^\s]+|git@[^\s:]+:[^\s]+|ssh://[^\s]+|file://[^\s]+|[A-Za-z]:[\\/][^\n]*|/[^\n]*)$")
_MARCADORES = re.compile(r"^(<{7}|={7}|>{7})( |$)", re.M)


def _opciones_credenciales(ruta) -> list[str]:
    """Si Git no tiene administrador de credenciales configurado, usa Git Credential Manager (si está instalado).

    Sin esto, Git intenta pedir usuario y contraseña por terminal y GitHub lo rechaza.
    No cambia la configuración del usuario: solo aplica a este comando.
    """
    configurado = _git(ruta, "config", "--get-all", "credential.helper", permitir_fallo=True).strip()
    if configurado or not shutil.which("git-credential-manager"):
        return []
    return ["-c", "credential.helper=", "-c", "credential.helper=manager"]


def _git_red(ruta: str | Path, *args: str, timeout: int = 120) -> subprocess.CompletedProcess:
    """Comando que puede usar la red (fetch/pull/push). Nunca pide datos por la terminal."""
    # Sin terminal: si faltan credenciales falla con mensaje en vez de quedarse esperando.
    # El administrador de credenciales de Git (ventana de inicio de sesión de GitHub) sí puede abrirse.
    entorno = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    try:
        return subprocess.run(
            ["git", *_opciones_credenciales(ruta), "-C", str(ruta), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=entorno,
        )
    except subprocess.TimeoutExpired as e:
        raise ErrorGit("La operación de red tardó demasiado. Revisa tu conexión o el acceso a GitHub.") from e


def _git_resultado(ruta, *args, timeout: int = 60) -> subprocess.CompletedProcess:
    """Como _git, pero devuelve el resultado completo aunque falle (para merges con conflictos)."""
    return _git_red(ruta, *args, timeout=timeout)


def _mensaje_red(resultado: subprocess.CompletedProcess) -> str:
    texto = (resultado.stderr or resultado.stdout or "").strip()
    bajo = texto.lower()
    if "authentication failed" in bajo or "could not read username" in bajo or "permission denied" in bajo or "403" in bajo:
        return (
            "GitHub rechazó el acceso. Inicia sesión una vez desde una terminal (por ejemplo con `git push` "
            "o `gh auth login`) para guardar tus credenciales y vuelve a intentar."
        )
    if "could not resolve host" in bajo or "unable to access" in bajo:
        return "No se pudo conectar con el servidor remoto. Revisa tu conexión a internet."
    if "rejected" in bajo and ("fetch first" in bajo or "non-fast-forward" in bajo):
        return "El remoto tiene cambios que no tienes. Usa 'Traer cambios (pull)' primero y vuelve a subir."
    if "does not appear to be a git repository" in bajo or "no configured push destination" in bajo:
        return "No hay un remoto configurado. Agrega la URL del repositorio de GitHub en la sección Remoto."
    return texto or "La operación de Git falló."


def _validar_rama_nueva(nombre: str) -> str:
    nombre = (nombre or "").strip()
    if not _NOMBRE_RAMA.match(nombre):
        raise ErrorGit("Nombre de rama no válido. Usa letras, números, '-', '_', '.' o '/' (ej. feature/ingesta).")
    return nombre


def _validar_archivos(ruta, archivos: list[str]) -> list[str]:
    raiz = raiz_repositorio(ruta)
    limpios = []
    for archivo in archivos:
        if not archivo or archivo.startswith("-"):
            raise ErrorGit(f"Ruta de archivo no válida: {archivo!r}")
        destino = (raiz / archivo).resolve()
        if raiz not in destino.parents:
            raise ErrorGit(f"El archivo está fuera del repositorio: {archivo}")
        limpios.append(archivo)
    return limpios


# ---------------------------------------------------------------- estado


def en_merge(ruta) -> bool:
    return bool(_git(ruta, "rev-parse", "-q", "--verify", "MERGE_HEAD", permitir_fallo=True).strip())


def estado(ruta) -> dict:
    """Rama, relación con el remoto y archivos cambiados (equivalente a `git status`)."""
    salida = _git(ruta, "status", "--porcelain=v2", "--branch", "-z", "--untracked-files=all")
    info = {"rama": None, "upstream": None, "adelante": 0, "atras": 0, "archivos": [], "en_merge": en_merge(ruta)}
    entradas = salida.split("\0")
    i = 0
    while i < len(entradas):
        e = entradas[i]
        i += 1
        if not e:
            continue
        if e.startswith("# branch.head "):
            cabeza = e.removeprefix("# branch.head ")
            info["rama"] = None if cabeza == "(detached)" else cabeza
        elif e.startswith("# branch.upstream "):
            info["upstream"] = e.removeprefix("# branch.upstream ")
        elif e.startswith("# branch.ab "):
            a, b = e.removeprefix("# branch.ab ").split()
            info["adelante"], info["atras"] = int(a), abs(int(b))
        elif e[0] in "12u":
            partes = e.split(" ")
            xy = partes[1]
            if e[0] == "1":
                archivo = " ".join(partes[8:])
            elif e[0] == "2":
                archivo = " ".join(partes[9:])
                i += 1  # la ruta original del renombrado viene en la siguiente entrada
            else:
                archivo = " ".join(partes[10:])
            info["archivos"].append(
                {
                    "archivo": archivo,
                    "preparado": xy[0] != "." and e[0] != "u",
                    "sin_preparar": xy[1] != "." or e[0] == "u",
                    "codigo": xy,
                    "conflicto": e[0] == "u",
                    "nuevo": False,
                }
            )
        elif e.startswith("? "):
            info["archivos"].append(
                {"archivo": e[2:], "preparado": False, "sin_preparar": True, "codigo": "??", "conflicto": False, "nuevo": True}
            )
    info["limpio"] = not info["archivos"]
    info["conflictos"] = [a["archivo"] for a in info["archivos"] if a["conflicto"]]
    return info


def diff_preparado(ruta, max_caracteres: int = 60000) -> dict:
    """Cambios preparados (staged) con la misma forma que motor_git.detalle_commit, para revisarlos antes del commit."""
    # Sin commits previos, git diff --cached compara contra un repositorio vacío
    archivos = _numstat(_git(ruta, "diff", "--cached", "--numstat", "--no-renames"))
    estados = {}
    for linea in _git(ruta, "diff", "--cached", "--name-status", "--no-renames").splitlines():
        partes = linea.split("\t")
        if len(partes) >= 2:
            estados[partes[-1]] = {"A": "agregado", "D": "eliminado"}.get(partes[0][0], "modificado")
    for a in archivos:
        a["estado"] = estados.get(a["archivo"], "modificado")
    diff = _git(ruta, "diff", "--cached", "--no-color", "--no-renames")
    return {
        "archivos": archivos,
        "diff": diff[:max_caracteres],
        "diff_truncado": len(diff) > max_caracteres,
        "estadisticas": {
            "archivos": len(archivos),
            "agregadas": sum(a["agregadas"] for a in archivos),
            "eliminadas": sum(a["eliminadas"] for a in archivos),
        },
    }


# ---------------------------------------------------------------- preparar y confirmar


def preparar(ruta, archivos: list[str] | None = None) -> None:
    """git add: todos los cambios si `archivos` es None."""
    if archivos is None:
        _git(ruta, "add", "-A")
    else:
        _git(ruta, "add", "--", *_validar_archivos(ruta, archivos))


def quitar_de_preparados(ruta, archivos: list[str]) -> None:
    archivos = _validar_archivos(ruta, archivos)
    if tiene_commits(ruta):
        _git(ruta, "restore", "--staged", "--", *archivos)
    else:
        _git(ruta, "rm", "--cached", "-q", "--", *archivos)


def hacer_commit(ruta, mensaje: str) -> str:
    mensaje = (mensaje or "").strip()
    if not mensaje:
        raise ErrorGit("Escribe un mensaje para el commit.")
    if not diff_preparado(ruta)["archivos"] and not en_merge(ruta):
        raise ErrorGit("No hay cambios preparados. Marca los archivos que quieres incluir.")
    resultado = subprocess.run(
        ["git", "-C", str(ruta), "commit", "-F", "-"],
        input=mensaje,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    if resultado.returncode != 0:
        texto = (resultado.stderr or resultado.stdout).strip()
        if "please tell me who you are" in texto.lower():
            texto = "Git no sabe quién eres. Configura git config user.name y user.email."
        raise ErrorGit(texto)
    return _git(ruta, "rev-parse", "HEAD").strip()


# ---------------------------------------------------------------- ramas


def crear_rama(ruta, nombre: str, cambiar: bool = True) -> None:
    nombre = _validar_rama_nueva(nombre)
    if cambiar:
        _git(ruta, "switch", "-c", nombre)
    else:
        _git(ruta, "branch", nombre)


def cambiar_rama(ruta, nombre: str) -> None:
    nombre = validar_ref(nombre)
    resultado = _git_resultado(ruta, "switch", nombre)
    if resultado.returncode != 0:
        texto = resultado.stderr.strip()
        if "would be overwritten" in texto:
            texto = "Tienes cambios sin confirmar que se perderían. Haz commit de tus cambios antes de cambiar de rama."
        raise ErrorGit(texto)


def eliminar_rama(ruta, nombre: str) -> None:
    """Solo elimina ramas ya fusionadas (git branch -d)."""
    nombre = validar_ref(nombre)
    resultado = _git_resultado(ruta, "branch", "-d", nombre)
    if resultado.returncode != 0:
        texto = resultado.stderr.strip()
        if "not fully merged" in texto:
            texto = f"La rama '{nombre}' tiene commits que no están fusionados. Haz merge primero."
        raise ErrorGit(texto)


# ---------------------------------------------------------------- remotos


def remotos(ruta) -> list[dict]:
    lista = {}
    for linea in _git(ruta, "remote", "-v").splitlines():
        partes = linea.split()
        if len(partes) >= 2:
            lista.setdefault(partes[0], {"nombre": partes[0], "url": partes[1]})
    return list(lista.values())


def agregar_remoto(ruta, nombre: str, url: str) -> None:
    nombre, url = (nombre or "origin").strip(), (url or "").strip()
    if not _NOMBRE_REMOTO.match(nombre):
        raise ErrorGit("Nombre de remoto no válido.")
    if not _URL_REMOTO.match(url):
        raise ErrorGit("URL no válida. Usa la URL del repositorio, por ejemplo https://github.com/usuario/proyecto.git")
    if any(r["nombre"] == nombre for r in remotos(ruta)):
        _git(ruta, "remote", "set-url", nombre, url)
    else:
        _git(ruta, "remote", "add", nombre, url)


def traer(ruta) -> dict:
    """git fetch: descarga cambios del remoto sin modificar tus archivos."""
    resultado = _git_red(ruta, "fetch", "--prune")
    if resultado.returncode != 0:
        raise ErrorGit(_mensaje_red(resultado))
    return estado(ruta)


def actualizar(ruta) -> dict:
    """git pull (con merge, nunca rebase). Si hay conflictos, quedan para resolverlos en el gestor."""
    if not estado(ruta)["upstream"]:
        raise ErrorGit("La rama actual no está conectada a una rama remota. Súbela primero con 'Subir (push)'.")
    resultado = _git_red(ruta, "pull", "--no-rebase", "--no-edit")
    est = estado(ruta)
    if resultado.returncode != 0 and not est["conflictos"]:
        raise ErrorGit(_mensaje_red(resultado))
    return {"conflictos": est["conflictos"], "salida": (resultado.stdout + resultado.stderr).strip(), "estado": est}


def subir(ruta, remoto: str = "origin") -> dict:
    """git push (sin --force). La primera vez conecta la rama con el remoto (-u)."""
    est = estado(ruta)
    if est["en_merge"]:
        raise ErrorGit("Hay un merge sin terminar. Resuelve los conflictos y completa el merge antes de subir.")
    if not est["rama"]:
        raise ErrorGit("No estás en ninguna rama.")
    if not tiene_commits(ruta):
        raise ErrorGit("El repositorio no tiene commits que subir.")
    if not remotos(ruta):
        raise ErrorGit("No hay un remoto configurado. Agrega la URL del repositorio de GitHub en la sección Remoto.")
    if est["upstream"]:
        resultado = _git_red(ruta, "push")
    else:
        if not _NOMBRE_REMOTO.match(remoto):
            raise ErrorGit("Nombre de remoto no válido.")
        resultado = _git_red(ruta, "push", "-u", remoto, est["rama"])
    if resultado.returncode != 0:
        raise ErrorGit(_mensaje_red(resultado))
    return {"salida": (resultado.stdout + resultado.stderr).strip(), "estado": estado(ruta)}


# ---------------------------------------------------------------- merge y conflictos


def previsualizar_merge(ruta, rama: str) -> dict:
    """Simula el merge de `rama` en la rama actual sin tocar archivos (git merge-tree)."""
    rama = validar_ref(rama)
    pendientes = int(_git(ruta, "rev-list", "--count", f"HEAD..{rama}").strip() or 0)
    if pendientes == 0:
        return {"rama": rama, "commits": 0, "conflictos": [], "limpio": True, "al_dia": True}
    resultado = _git_resultado(ruta, "merge-tree", "--write-tree", "--name-only", "--no-messages", "HEAD", rama)
    if resultado.returncode not in (0, 1):
        raise ErrorGit(resultado.stderr.strip() or "No se pudo simular el merge.")
    lineas = resultado.stdout.split("\n")
    conflictos = [l for l in lineas[1:] if l.strip()] if resultado.returncode == 1 else []
    return {"rama": rama, "commits": pendientes, "conflictos": conflictos, "limpio": not conflictos, "al_dia": False}


def fusionar(ruta, rama: str) -> dict:
    """git merge <rama> en la rama actual. Si hay conflictos, el merge queda abierto para resolverlos."""
    rama = validar_ref(rama)
    est = estado(ruta)
    if est["en_merge"]:
        raise ErrorGit("Ya hay un merge en curso. Termínalo o cancélalo primero.")
    if any(not a["nuevo"] for a in est["archivos"]):
        raise ErrorGit("Tienes cambios sin confirmar. Haz commit antes de hacer merge.")
    resultado = _git_resultado(ruta, "merge", "--no-edit", rama)
    est = estado(ruta)
    if resultado.returncode != 0 and not est["conflictos"]:
        raise ErrorGit(resultado.stderr.strip() or resultado.stdout.strip())
    return {"rama": rama, "conflictos": est["conflictos"], "salida": (resultado.stdout + resultado.stderr).strip()}


def detalle_conflicto(ruta, archivo: str) -> dict:
    """Versiones del archivo en conflicto: base (ancestro común), nuestra (rama actual) y de la otra rama."""
    if archivo not in estado(ruta)["conflictos"]:
        raise ErrorGit(f"El archivo no está en conflicto: {archivo}")
    raiz = raiz_repositorio(ruta)

    def version(etapa: int) -> str | None:
        texto = _git(ruta, "show", f":{etapa}:{archivo}", permitir_fallo=True)
        return texto if texto else None

    actual = raiz / archivo
    return {
        "archivo": archivo,
        "con_marcadores": actual.read_text(encoding="utf-8", errors="replace") if actual.exists() else "",
        "base": version(1),
        "nuestra": version(2),
        "otra": version(3),
        "rama_otra": _git(ruta, "name-rev", "--name-only", "MERGE_HEAD", permitir_fallo=True).strip() or None,
    }


def resolver_conflicto(ruta, archivo: str, contenido: str | None = None, usar: str | None = None) -> None:
    """Resuelve un archivo: con una versión completa ('nuestra' / 'otra') o con el contenido escrito por el usuario."""
    if archivo not in estado(ruta)["conflictos"]:
        raise ErrorGit(f"El archivo no está en conflicto: {archivo}")
    [archivo] = _validar_archivos(ruta, [archivo])
    if usar in ("nuestra", "otra"):
        opcion = "--ours" if usar == "nuestra" else "--theirs"
        resultado = _git_resultado(ruta, "checkout", opcion, "--", archivo)
        if resultado.returncode != 0:
            # La versión no existe (el archivo se borró en esa rama): resolver = eliminarlo
            _git(ruta, "rm", "-q", "--", archivo)
            return
    elif contenido is not None:
        if _MARCADORES.search(contenido):
            raise ErrorGit("El contenido todavía tiene marcadores de conflicto (<<<<<<<, =======, >>>>>>>).")
        destino = raiz_repositorio(ruta) / archivo
        destino.write_text(contenido, encoding="utf-8", newline="")
    else:
        raise ErrorGit("Indica el contenido resuelto o qué versión usar.")
    _git(ruta, "add", "--", archivo)


def cancelar_merge(ruta) -> None:
    if not en_merge(ruta):
        raise ErrorGit("No hay ningún merge en curso.")
    _git(ruta, "merge", "--abort")


def completar_merge(ruta) -> str:
    est = estado(ruta)
    if not est["en_merge"]:
        raise ErrorGit("No hay ningún merge en curso.")
    if est["conflictos"]:
        raise ErrorGit(f"Aún hay {len(est['conflictos'])} archivo(s) en conflicto.")
    resultado = _git_resultado(ruta, "commit", "--no-edit")
    if resultado.returncode != 0:
        raise ErrorGit(resultado.stderr.strip() or resultado.stdout.strip())
    return _git(ruta, "rev-parse", "HEAD").strip()
