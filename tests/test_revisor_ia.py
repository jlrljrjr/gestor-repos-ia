"""Prueba la combinación reglas + IA y el proveedor compatible, con respuestas simuladas (sin llamar a APIs)."""

import dataclasses
import json

import httpx
import pytest

from backend.app import db, motor_git, repositorios
from backend.app.revision_ia import compatible, ia, llm, revisor


@pytest.fixture
def repo_registrado(repo_git, monkeypatch):
    monkeypatch.setattr(repositorios, "escanear_en_segundo_plano", lambda _id: None)
    db.inicializar()
    with db.conectar() as c:
        c.executescript("DELETE FROM notificaciones; DELETE FROM revisiones; DELETE FROM repos;")
    monkeypatch.setattr(ia, "disponible", lambda: True)
    monkeypatch.setattr(ia, "etiqueta_proveedor", lambda: "groq:modelo-prueba")
    return repositorios.registrar(str(repo_git), "Prueba IA")


def test_la_ia_no_baja_la_prioridad_de_las_reglas(repo_registrado, monkeypatch):
    def respuesta_simulada(commit, resultado_reglas):
        return ia.normalizar_revision(
            {
                "resumen": "Agrega la configuración del modelo.",
                "prioridad": "info",  # la IA dice que no es grave…
                "calidad_mensaje": "buena",
                "comentario_mensaje": "Claro.",
                "hallazgos": [{"severidad": "advertencia", "archivo": "config.py", "descripcion": "Falta validar la llave."}],
                "sugerencias": ["Leer la llave desde variables de entorno."],
            }
        )

    monkeypatch.setattr(ia, "revisar_commit_ia", respuesta_simulada)
    hash_secreto = motor_git.historial(repo_registrado["ruta"])[1]["hash"]
    revision = revisor.revisar_commit(repo_registrado, hash_secreto)

    assert revision["prioridad"] == "critico"  # …pero las reglas encontraron un secreto
    assert revision["resumen"] == "Agrega la configuración del modelo."
    assert revision["proveedor"] == "groq:modelo-prueba"
    assert {h["origen"] for h in revision["hallazgos"]} == {"regla", "ia"}
    assert revision["sugerencias"] == ["Leer la llave desde variables de entorno."]


def test_si_la_ia_falla_se_guardan_las_reglas(repo_registrado, monkeypatch):
    def falla(commit, resultado_reglas):
        raise llm.ErrorLLM("No se pudo conectar con la API.")

    monkeypatch.setattr(ia, "revisar_commit_ia", falla)
    hash_commit = motor_git.historial(repo_registrado["ruta"])[0]["hash"]
    revision = revisor.revisar_commit(repo_registrado, hash_commit)

    assert revision["estado"] == "error"
    assert "conectar" in revision["error"]
    assert revision["calidad_mensaje"] == "mala"  # las reglas sí corrieron


def test_el_mensaje_para_la_ia_incluye_el_contexto(repo_git):
    commit = motor_git.detalle_commit(repo_git, motor_git.historial(repo_git)[1]["hash"])
    texto = llm.construir_mensaje(commit, {"hallazgos": [{"severidad": "critico", "archivo": ".env", "descripcion": "x"}]})
    assert "<diff>" in texto and "config.py" in texto and "[critico] .env" in texto


# ------------------------------------------------------------- proveedor compatible (Groq, Gemini, Ollama, Grok)


@pytest.fixture
def config_groq(monkeypatch):
    nueva = dataclasses.replace(
        compatible.config, llm_proveedor="groq", llm_url_base="https://api.groq.com/openai/v1", llm_modelo="m", llm_api_key="k"
    )
    monkeypatch.setattr(compatible, "config", nueva)
    monkeypatch.setattr(ia, "config", nueva)


def _simular_api(monkeypatch, estado=200, contenido="{}", llamadas=None):
    def post(url, headers, json, timeout):
        if llamadas is not None:
            llamadas.append({"url": url, "headers": headers, "json": json})
        cuerpo = {"choices": [{"message": {"content": contenido}, "finish_reason": "stop"}]}
        return httpx.Response(estado, json=cuerpo if estado == 200 else {"error": "x"})

    monkeypatch.setattr(compatible.httpx, "post", post)


def test_proveedor_compatible_envia_y_normaliza(config_groq, monkeypatch, repo_git):
    llamadas = []
    respuesta = "```json\n" + json.dumps(
        {"resumen": "Cambio", "prioridad": "CRÍTICO", "hallazgos": [{"severidad": "rara", "descripcion": "algo"}], "sugerencias": None}
    ) + "\n```"
    _simular_api(monkeypatch, contenido=respuesta, llamadas=llamadas)

    commit = motor_git.detalle_commit(repo_git, motor_git.historial(repo_git)[0]["hash"])
    resultado = ia.revisar_commit_ia(commit, {"hallazgos": []})

    assert llamadas[0]["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert llamadas[0]["headers"]["Authorization"] == "Bearer k"
    assert llamadas[0]["json"]["response_format"] == {"type": "json_object"}
    assert resultado["prioridad"] == "critico"
    assert resultado["calidad_mensaje"] == "regular"
    assert resultado["hallazgos"][0]["severidad"] == "info" and resultado["hallazgos"][0]["origen"] == "ia"
    assert resultado["sugerencias"] == []


@pytest.mark.parametrize("estado, texto", [(401, "Llave"), (429, "límite"), (404, "no existe")])
def test_proveedor_compatible_errores(config_groq, monkeypatch, estado, texto):
    _simular_api(monkeypatch, estado=estado)
    with pytest.raises(llm.ErrorLLM, match=texto):
        ia.pedir_json("sistema", "mensaje", {"type": "object"})
