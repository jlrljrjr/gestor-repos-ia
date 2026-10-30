from backend.app import motor_git
from backend.app.revision_ia import reglas


def _detalle(repo, indice):
    return motor_git.detalle_commit(repo, motor_git.historial(repo)[indice]["hash"])


def test_commit_limpio(repo_git):
    r = reglas.revisar(_detalle(repo_git, 2))
    assert r["prioridad"] == "info"
    assert r["calidad_mensaje"] == "buena"


def test_detecta_secreto_y_env(repo_git):
    r = reglas.revisar(_detalle(repo_git, 1))
    assert r["prioridad"] == "critico"
    archivos = {h["archivo"] for h in r["hallazgos"] if h["severidad"] == "critico"}
    assert {".env", "config.py"} <= archivos
    linea = next(h["linea"] for h in r["hallazgos"] if h["archivo"] == "config.py")
    assert linea == 1


def test_mensaje_generico_y_todo(repo_git):
    r = reglas.revisar(_detalle(repo_git, 0))
    assert r["calidad_mensaje"] == "mala"
    assert any("TODO" in h["descripcion"] for h in r["hallazgos"])


def test_plantillas_no_son_sensibles():
    commit = {
        "archivos": [{"archivo": "config/.env.example", "agregadas": 1, "eliminadas": 0, "estado": "agregado"}],
        "diff": "+++ b/config/.env.example\n@@ -0,0 +1 @@\n+LLM_API_KEY=\n",
        "mensaje": "Agrega plantilla de configuración",
        "estadisticas": {"archivos": 1, "agregadas": 1, "eliminadas": 0},
    }
    assert reglas.revisar(commit)["prioridad"] == "info"


def test_evaluar_mensaje():
    assert reglas.evaluar_mensaje("")[0] == "mala"
    assert reglas.evaluar_mensaje("wip")[0] == "mala"
    assert reglas.evaluar_mensaje("x" * 90)[0] == "regular"
    assert reglas.evaluar_mensaje("Agrega módulo de ingesta de PDFs")[0] == "buena"
