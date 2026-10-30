"""Llamadas a proveedores con API compatible con OpenAI (/chat/completions).

Sirve para opciones gratuitas o de prueba: Groq, Gemini (Google), Ollama (local) y Grok (xAI).
"""

import json

import httpx

from ..config import config
from .llm import ErrorLLM


def _extraer_json(texto: str) -> dict:
    texto = (texto or "").strip()
    if texto.startswith("```"):  # algunos modelos envuelven el JSON en un bloque de código
        texto = texto.strip("`").removeprefix("json").strip()
    try:
        return json.loads(texto)
    except json.JSONDecodeError:
        inicio, fin = texto.find("{"), texto.rfind("}")
        if inicio != -1 and fin > inicio:
            try:
                return json.loads(texto[inicio : fin + 1])
            except json.JSONDecodeError:
                pass
    raise ErrorLLM("El modelo devolvió una respuesta que no es JSON válido.")


def pedir_json_compatible(sistema: str, mensaje: str, esquema: dict) -> dict:
    if not config.llm_url_base:
        raise ErrorLLM("Falta LLM_URL_BASE en config/.env.")
    if not config.llm_modelo:
        raise ErrorLLM("Falta LLM_MODELO en config/.env.")

    encabezados = {"Content-Type": "application/json"}
    if config.llm_api_key:
        encabezados["Authorization"] = f"Bearer {config.llm_api_key}"

    instruccion = (
        "\n\nResponde únicamente con un objeto JSON válido (sin texto antes ni después) que cumpla este esquema:\n"
        + json.dumps(esquema, ensure_ascii=False)
    )
    cuerpo = {
        "model": config.llm_modelo,
        "messages": [
            {"role": "system", "content": sistema + instruccion},
            {"role": "user", "content": mensaje},
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0.2,
    }

    try:
        respuesta = httpx.post(
            config.llm_url_base.rstrip("/") + "/chat/completions",
            headers=encabezados,
            json=cuerpo,
            timeout=180,
        )
    except httpx.ConnectError as e:
        if config.llm_proveedor == "ollama":
            raise ErrorLLM("No se pudo conectar con Ollama. ¿Está abierto? (ollama serve)") from e
        raise ErrorLLM(f"No se pudo conectar con {config.llm_url_base}.") from e
    except httpx.TimeoutException as e:
        raise ErrorLLM("El modelo tardó demasiado en responder.") from e

    if respuesta.status_code in (401, 403):
        raise ErrorLLM("Llave de API no válida o sin permisos. Revisa LLM_API_KEY en config/.env.")
    if respuesta.status_code == 429:
        raise ErrorLLM("Se alcanzó el límite gratuito de la API. Intenta de nuevo más tarde.")
    if respuesta.status_code == 404:
        raise ErrorLLM(f"El modelo '{config.llm_modelo}' no existe en este proveedor. Revisa LLM_MODELO.")
    if respuesta.status_code >= 400:
        raise ErrorLLM(f"La API respondió con error {respuesta.status_code}: {respuesta.text[:200]}")

    try:
        eleccion = respuesta.json()["choices"][0]
        texto = eleccion["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError) as e:
        raise ErrorLLM("Respuesta inesperada de la API.") from e
    if eleccion.get("finish_reason") == "length":
        raise ErrorLLM("La respuesta del modelo quedó incompleta (texto demasiado largo para este modelo).")

    return _extraer_json(texto)
