"""Flujo de trabajo completo contra un remoto local que hace de GitHub: commit, ramas, push/pull, merge y conflictos."""

import subprocess

import pytest
from fastapi.testclient import TestClient

from backend.app import db, repositorios
from backend.app.main import app
from backend.app.revision_ia import asistente, ia
from tests.conftest import commit, git


@pytest.fixture
def cliente(monkeypatch):
    monkeypatch.setattr(repositorios, "escanear_en_segundo_plano", lambda _id: None)
    db.inicializar()
    with db.conectar() as c:
        c.executescript("DELETE FROM notificaciones; DELETE FROM revisiones; DELETE FROM repos;")
    with TestClient(app) as cliente:
        yield cliente


@pytest.fixture
def entorno(cliente, repo_git, tmp_path):
    """Repo registrado + remoto 'GitHub' local (repositorio bare)."""
    remoto = tmp_path / "github.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remoto)], check=True)
    repo = cliente.post("/api/repos", json={"ruta": str(repo_git), "nombre": "Prueba"}).json()
    base = f"/api/repos/{repo['id']}"
    return {"cliente": cliente, "ruta": repo_git, "remoto": remoto, "base": base}


def _ok(respuesta, codigo=200):
    assert respuesta.status_code == codigo, respuesta.text
    return respuesta.json()


def test_commit_desde_el_gestor(entorno):
    c, base, ruta = entorno["cliente"], entorno["base"], entorno["ruta"]
    (ruta / "nuevo.py").write_text("print('hola')\n", encoding="utf-8")
    (ruta / "README.md").write_text("# Proyecto\nMás texto\n", encoding="utf-8")

    datos = _ok(c.get(f"{base}/cambios"))
    assert {a["archivo"] for a in datos["estado"]["archivos"]} == {"nuevo.py", "README.md"}
    assert datos["preparados"]["archivos"] == []

    _ok(c.post(f"{base}/preparar", json={"archivos": ["nuevo.py"]}))
    datos = _ok(c.get(f"{base}/cambios"))
    assert [a["archivo"] for a in datos["preparados"]["archivos"]] == ["nuevo.py"]

    assert c.post(f"{base}/commit", json={"mensaje": "  "}).status_code == 400
    hash_commit = _ok(c.post(f"{base}/commit", json={"mensaje": "Agrega saludo"}))["hash"]
    assert len(hash_commit) == 40
    restantes = _ok(c.get(f"{base}/cambios"))["estado"]["archivos"]
    assert [a["archivo"] for a in restantes] == ["README.md"]  # lo no preparado sigue pendiente


def test_commit_con_secreto_se_bloquea(entorno):
    c, base, ruta = entorno["cliente"], entorno["base"], entorno["ruta"]
    (ruta / ".env.local").write_text("TOKEN=1\n", encoding="utf-8")
    _ok(c.post(f"{base}/preparar", json={}))
    previa = _ok(c.get(f"{base}/cambios"))["revision_previa"]
    assert previa["prioridad"] == "critico"

    bloqueado = c.post(f"{base}/commit", json={"mensaje": "Agrega configuración local"})
    assert bloqueado.status_code == 409
    assert bloqueado.json()["detail"]["hallazgos"][0]["archivo"] == ".env.local"

    _ok(c.post(f"{base}/quitar-preparados", json={"archivos": [".env.local"]}))
    assert _ok(c.get(f"{base}/cambios"))["preparados"]["archivos"] == []


def test_push_y_pull_con_remoto(entorno, tmp_path):
    c, base, ruta, remoto = entorno["cliente"], entorno["base"], entorno["ruta"], entorno["remoto"]

    assert "remoto" in c.post(f"{base}/push").json()["detail"].lower()  # sin remoto todavía
    assert c.post(f"{base}/remoto", json={"url": "no es una url"}).status_code == 400
    _ok(c.post(f"{base}/remoto", json={"nombre": "origin", "url": str(remoto)}))

    estado = _ok(c.post(f"{base}/push"))["estado"]
    assert estado["upstream"] == "origin/main" and estado["adelante"] == 0

    # Otro integrante del equipo sube un cambio
    companero = tmp_path / "companero"
    subprocess.run(["git", "clone", "-q", str(remoto), str(companero)], check=True)
    git(companero, "config", "user.name", "Compañero")
    git(companero, "config", "user.email", "c@example.com")
    commit(companero, {"docs.md": "Notas\n"}, "Agrega notas del equipo")
    git(companero, "push", "-q")

    assert _ok(c.post(f"{base}/fetch"))["atras"] == 1
    resultado = _ok(c.post(f"{base}/pull"))
    assert resultado["conflictos"] == [] and (ruta / "docs.md").exists()

    commit(ruta, {"local.txt": "x\n"}, "Cambio local")
    assert _ok(c.get(f"{base}/cambios"))["estado"]["adelante"] == 1
    _ok(c.post(f"{base}/push"))
    titulos = [n["titulo"] for n in c.get("/api/notificaciones").json()]
    assert any("Cambios subidos" in t for t in titulos)


def _preparar_conflicto(c, base, ruta):
    _ok(c.post(f"{base}/ramas", json={"nombre": "feature/validacion"}))
    commit(ruta, {"app.py": "def sumar(a, b):\n    return int(a) + int(b)\n"}, "Convierte a enteros")
    _ok(c.post(f"{base}/cambiar-rama", json={"nombre": "main"}))
    commit(ruta, {"app.py": "def sumar(a, b):\n    return float(a) + float(b)\n"}, "Convierte a flotantes")


def test_merge_con_conflicto_y_resolucion(entorno):
    c, base, ruta = entorno["cliente"], entorno["base"], entorno["ruta"]
    _preparar_conflicto(c, base, ruta)

    vista = _ok(c.get(f"{base}/merge/previsualizar", params={"rama": "feature/validacion"}))
    assert vista["conflictos"] == ["app.py"] and vista["commits"] == 1
    assert _ok(c.get(f"{base}/cambios"))["estado"]["en_merge"] is False  # la simulación no toca nada

    resultado = _ok(c.post(f"{base}/merge", json={"nombre": "feature/validacion"}))
    assert resultado["conflictos"] == ["app.py"]
    assert c.post(f"{base}/push").status_code == 400  # no se sube un merge a medias
    assert c.post(f"{base}/merge/completar").status_code == 400

    detalle = _ok(c.get(f"{base}/conflictos/detalle", params={"archivo": "app.py"}))
    assert "int(a)" in detalle["otra"] and "float(a)" in detalle["nuestra"] and "<<<<<<<" in detalle["con_marcadores"]

    assert c.post(f"{base}/conflictos/resolver", json={"archivo": "app.py", "contenido": detalle["con_marcadores"]}).status_code == 400
    assert c.post(f"{base}/conflictos/resolver", json={"archivo": "../fuera.py", "usar": "otra"}).status_code == 400

    resuelto = "def sumar(a, b):\n    return float(a) + float(b)  # acepta enteros y decimales\n"
    assert _ok(c.post(f"{base}/conflictos/resolver", json={"archivo": "app.py", "contenido": resuelto}))["pendientes"] == []
    _ok(c.post(f"{base}/merge/completar"))
    assert (ruta / "app.py").read_text(encoding="utf-8") == resuelto
    assert _ok(c.get(f"{base}/cambios"))["estado"]["en_merge"] is False

    _ok(c.post(f"{base}/eliminar-rama", json={"nombre": "feature/validacion"}))  # ya fusionada


def test_cancelar_merge_y_usar_version(entorno):
    c, base, ruta = entorno["cliente"], entorno["base"], entorno["ruta"]
    _preparar_conflicto(c, base, ruta)
    assert c.post(f"{base}/eliminar-rama", json={"nombre": "feature/validacion"}).status_code == 400  # no fusionada

    _ok(c.post(f"{base}/merge", json={"nombre": "feature/validacion"}))
    _ok(c.post(f"{base}/merge/cancelar"))
    assert "float" in (ruta / "app.py").read_text(encoding="utf-8")

    _ok(c.post(f"{base}/merge", json={"nombre": "feature/validacion"}))
    _ok(c.post(f"{base}/conflictos/resolver", json={"archivo": "app.py", "usar": "otra"}))
    _ok(c.post(f"{base}/merge/completar"))
    assert "int(a)" in (ruta / "app.py").read_text(encoding="utf-8")


def test_sugerencia_de_conflicto_con_ia(entorno, monkeypatch):
    c, base, ruta = entorno["cliente"], entorno["base"], entorno["ruta"]
    _preparar_conflicto(c, base, ruta)
    _ok(c.post(f"{base}/merge", json={"nombre": "feature/validacion"}))

    recibido = {}

    def pedir_json(sistema, mensaje, esquema):
        recibido["mensaje"] = mensaje
        return {"explicacion": "Ambas ramas cambian la conversión.", "contenido_resuelto": "x = 1\n", "confianza": "media", "puntos_a_revisar": ["Probar"]}

    monkeypatch.setattr(ia, "disponible", lambda: True)
    monkeypatch.setattr(ia, "etiqueta_proveedor", lambda: "groq:m")
    monkeypatch.setattr(ia, "pedir_json", pedir_json)

    sugerencia = _ok(c.post(f"{base}/conflictos/sugerir", json={"archivo": "app.py"}))
    assert sugerencia["confianza"] == "media" and sugerencia["contenido_resuelto"] == "x = 1\n"
    assert "<nuestra>" in recibido["mensaje"] and "float(a)" in recibido["mensaje"] and "int(a)" in recibido["mensaje"]
    assert "<<<<<<<" in (ruta / "app.py").read_text(encoding="utf-8")  # la sugerencia no se aplica sola


def test_ramas_invalidas_y_sin_ia(entorno, monkeypatch):
    c, base = entorno["cliente"], entorno["base"]
    for nombre in ["-x", "a..b", "con espacio", "fin/"]:
        assert c.post(f"{base}/ramas", json={"nombre": nombre}).status_code == 400
    monkeypatch.setattr(ia, "disponible", lambda: False)
    assert c.post(f"{base}/sugerir-mensaje").status_code == 502
    assert asistente.MAX_CARACTERES > 0
