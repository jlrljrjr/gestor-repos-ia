import pytest
from fastapi.testclient import TestClient

from backend.app import db, repositorios
from backend.app.main import app
from tests.conftest import commit


@pytest.fixture
def cliente(monkeypatch):
    # En pruebas el escaneo inicial corre en el mismo hilo para que el resultado sea predecible
    monkeypatch.setattr(repositorios, "escanear_en_segundo_plano", repositorios.escanear)
    db.inicializar()
    with db.conectar() as c:
        c.executescript("DELETE FROM notificaciones; DELETE FROM revisiones; DELETE FROM repos;")
    with TestClient(app) as cliente:
        yield cliente


def _registrar(cliente, ruta):
    respuesta = cliente.post("/api/repos", json={"ruta": str(ruta), "nombre": "Prueba"})
    assert respuesta.status_code == 201
    return respuesta.json()


def test_flujo_completo(cliente, repo_git):
    repo = _registrar(cliente, repo_git)

    revisiones = cliente.get("/api/revisiones", params={"repo_id": repo["id"]}).json()
    assert len(revisiones) == 3
    assert {r["prioridad"] for r in revisiones} == {"info", "advertencia", "critico"}

    commits = cliente.get(f"/api/repos/{repo['id']}/commits").json()
    assert all(c["revision"] for c in commits)

    detalle = cliente.get(f"/api/repos/{repo['id']}/commits/{commits[1]['hash']}").json()
    assert detalle["revision"]["prioridad"] == "critico"

    # 1 notificación de registro + 1 por commit revisado
    assert len(cliente.get("/api/notificaciones?no_leidas=true").json()) == 4

    # Commit nuevo: se detecta, se revisa una sola vez y genera notificación
    commit(repo_git, {"modulo.py": "def f():\n    return 1\n"}, "Agrega módulo de prueba")
    assert cliente.post(f"/api/repos/{repo['id']}/escanear").json()["revisados"] == 1
    assert cliente.post(f"/api/repos/{repo['id']}/escanear").json()["revisados"] == 0

    panel = cliente.get("/api/panel").json()
    assert panel["total_repos"] == 1 and panel["total_revisiones"] == 4 and panel["no_leidas"] == 5

    # Revisar de nuevo reemplaza la revisión en lugar de duplicarla
    cliente.post(f"/api/repos/{repo['id']}/commits/{commits[0]['hash']}/revisar")
    assert cliente.get("/api/panel").json()["total_revisiones"] == 4

    assert cliente.post("/api/notificaciones/leer-todas").json()["marcadas"] == 6
    assert cliente.get("/api/panel").json()["no_leidas"] == 0


def test_errores(cliente, repo_git, tmp_path):
    assert cliente.post("/api/repos", json={"ruta": str(tmp_path / "no_existe")}).status_code == 400
    repo = _registrar(cliente, repo_git)
    assert cliente.post("/api/repos", json={"ruta": str(repo_git)}).status_code == 409
    assert cliente.get("/api/repos/999").status_code == 404
    assert cliente.get(f"/api/repos/{repo['id']}/commits/zzz").status_code == 400
    assert cliente.get(f"/api/repos/{repo['id']}/archivo", params={"ruta": "../secreto"}).status_code == 400


def test_quitar_repo_no_borra_archivos(cliente, repo_git):
    repo = _registrar(cliente, repo_git)
    assert cliente.delete(f"/api/repos/{repo['id']}").status_code == 204
    assert cliente.get("/api/repos").json() == []
    assert (repo_git / "app.py").exists()


def test_interfaz_se_sirve(cliente):
    respuesta = cliente.get("/")
    assert respuesta.status_code == 200 and "RepoIA" in respuesta.text
