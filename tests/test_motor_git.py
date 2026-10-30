import pytest

from backend.app import motor_git
from tests.conftest import git


def test_detecta_repositorio(repo_git, tmp_path):
    assert motor_git.raiz_repositorio(repo_git) == repo_git.resolve()
    otra = tmp_path / "no_es_repo"
    otra.mkdir()
    with pytest.raises(motor_git.ErrorGit):
        motor_git.raiz_repositorio(otra)


def test_historial_y_ramas(repo_git):
    commits = motor_git.historial(repo_git)
    assert [c["asunto"] for c in commits] == ["fix", "Configura la conexión con el modelo", "Agrega README y función sumar"]
    assert motor_git.rama_actual(repo_git) == "main"
    assert [r["nombre"] for r in motor_git.ramas(repo_git)] == ["main"]


def test_detalle_del_primer_commit(repo_git):
    primero = motor_git.historial(repo_git)[-1]
    detalle = motor_git.detalle_commit(repo_git, primero["hash"])
    assert {a["archivo"] for a in detalle["archivos"]} == {"README.md", "app.py"}
    assert all(a["estado"] == "agregado" for a in detalle["archivos"])
    assert "+def sumar" in detalle["diff"]


def test_commits_nuevos(repo_git):
    todos = [c["hash"] for c in motor_git.historial(repo_git)]
    assert motor_git.commits_nuevos(repo_git, None, limite_inicial=2) == list(reversed(todos[:2]))
    assert motor_git.commits_nuevos(repo_git, todos[-1]) == list(reversed(todos[:2]))
    assert motor_git.commits_nuevos(repo_git, todos[0]) == []


def test_archivos_y_comparacion(repo_git):
    assert "app.py" in motor_git.arbol(repo_git)
    assert "TODO" in motor_git.contenido_archivo(repo_git, "app.py")["contenido"]
    git(repo_git, "checkout", "-q", "-b", "nueva")
    (repo_git / "nuevo.txt").write_text("hola\n", encoding="utf-8")
    git(repo_git, "add", "-A")
    git(repo_git, "commit", "-q", "-m", "Archivo nuevo en otra rama")
    r = motor_git.comparar_ramas(repo_git, "main", "nueva")
    assert len(r["commits"]) == 1 and r["archivos"][0]["archivo"] == "nuevo.txt"


@pytest.mark.parametrize("ref", ["--output=x", "main..otra", "a b"])
def test_rechaza_referencias_peligrosas(repo_git, ref):
    with pytest.raises(motor_git.ErrorGit):
        motor_git.historial(repo_git, ref)
