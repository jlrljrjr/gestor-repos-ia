"""Punto único para usar la IA, sea cual sea el proveedor configurado."""

from ..config import PROVEEDORES_COMPATIBLES, config
from .llm import ESQUEMA_RESPUESTA, PROMPT_SISTEMA, ErrorLLM, construir_mensaje

SEVERIDADES = ("info", "advertencia", "critico")
CALIDADES = ("buena", "regular", "mala")


def disponible() -> bool:
    return config.llm_proveedor == "anthropic" or config.llm_proveedor in PROVEEDORES_COMPATIBLES


def etiqueta_proveedor() -> str:
    return f"{config.llm_proveedor}:{config.llm_modelo}"


def pedir_json(sistema: str, mensaje: str, esquema: dict) -> dict:
    """Envía un prompt al proveedor configurado y devuelve la respuesta JSON como dict."""
    if config.llm_proveedor == "anthropic":
        from .llm import pedir_json_claude

        datos = pedir_json_claude(sistema, mensaje, esquema)
    elif config.llm_proveedor in PROVEEDORES_COMPATIBLES:
        from .compatible import pedir_json_compatible

        datos = pedir_json_compatible(sistema, mensaje, esquema)
    else:
        raise ErrorLLM("No hay un proveedor de IA configurado (LLM_PROVEEDOR=ninguno).")
    if not isinstance(datos, dict):
        raise ErrorLLM("El modelo no devolvió un objeto JSON.")
    return datos


def _elegir(valor, opciones, defecto):
    valor = str(valor or "").strip().lower().replace("í", "i")
    return valor if valor in opciones else defecto


def normalizar_revision(datos: dict) -> dict:
    """Los modelos sin salida estructurada estricta pueden desviarse del esquema: se corrige aquí."""
    hallazgos = []
    for h in datos.get("hallazgos") or []:
        if isinstance(h, dict) and h.get("descripcion"):
            hallazgos.append(
                {
                    "severidad": _elegir(h.get("severidad"), SEVERIDADES, "info"),
                    "archivo": str(h.get("archivo") or "") or None,
                    "descripcion": str(h["descripcion"]),
                    "linea": None,
                    "origen": "ia",
                }
            )
    return {
        "resumen": str(datos.get("resumen") or ""),
        "prioridad": _elegir(datos.get("prioridad"), SEVERIDADES, "info"),
        "calidad_mensaje": _elegir(datos.get("calidad_mensaje"), CALIDADES, "regular"),
        "comentario_mensaje": str(datos.get("comentario_mensaje") or ""),
        "hallazgos": hallazgos,
        "sugerencias": [str(s) for s in (datos.get("sugerencias") or []) if s],
    }


def revisar_commit_ia(commit: dict, resultado_reglas: dict) -> dict:
    datos = pedir_json(PROMPT_SISTEMA, construir_mensaje(commit, resultado_reglas), ESQUEMA_RESPUESTA)
    return normalizar_revision(datos)
