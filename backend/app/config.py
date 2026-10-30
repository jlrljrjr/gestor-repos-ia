"""Configuración del gestor. Se lee de config/.env (ver config/.env.example)."""

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# Carpeta raíz del proyecto 03 (…/03_gestor_repositorios_ia)
RAIZ = Path(__file__).resolve().parents[2]

load_dotenv(RAIZ / "config" / ".env")

# Proveedores con API compatible con OpenAI: (URL base, variable de la llave, modelo sugerido)
PROVEEDORES_COMPATIBLES = {
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY", "llama-3.3-70b-versatile"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY", "gemini-2.5-flash"),
    "ollama": ("http://localhost:11434/v1", None, "llama3.1"),
    "grok": ("https://api.x.ai/v1", "XAI_API_KEY", ""),
    "compatible": ("", None, ""),
}
NOMBRES_PROVEEDOR = {
    "anthropic": "Claude",
    "groq": "Groq",
    "gemini": "Gemini",
    "ollama": "Ollama (local)",
    "grok": "Grok",
    "compatible": "API compatible",
    "ninguno": "Reglas",
}


def _ruta(valor: str) -> Path:
    """Convierte rutas relativas en rutas a partir de la raíz del proyecto."""
    p = Path(valor)
    return p if p.is_absolute() else (RAIZ / p).resolve()


@dataclass(frozen=True)
class Config:
    # "anthropic", "groq", "gemini", "ollama", "grok", "compatible" o "ninguno" (solo reglas)
    llm_proveedor: str
    llm_modelo: str
    llm_esfuerzo: str
    llm_url_base: str
    llm_api_key: str
    ruta_bd: Path
    repo_prueba: Path | None
    intervalo_revision_seg: int
    commits_al_registrar: int
    max_caracteres_diff: int

    @property
    def nombre_proveedor(self) -> str:
        return NOMBRES_PROVEEDOR.get(self.llm_proveedor, self.llm_proveedor)


def cargar_config() -> Config:
    proveedor = os.getenv("LLM_PROVEEDOR", "").strip().lower()
    if not proveedor:
        # Si hay credenciales de Anthropic se usa Claude; si no, solo reglas
        proveedor = "anthropic" if os.getenv("ANTHROPIC_API_KEY") else "ninguno"

    modelo = os.getenv("LLM_MODELO", "").strip()
    url_base, api_key = "", ""
    if proveedor == "anthropic":
        modelo = modelo or "claude-opus-5-5"
    elif proveedor in PROVEEDORES_COMPATIBLES:
        url_defecto, variable_llave, modelo_defecto = PROVEEDORES_COMPATIBLES[proveedor]
        url_base = os.getenv("LLM_URL_BASE", "").strip() or url_defecto
        api_key = os.getenv("LLM_API_KEY", "").strip() or (os.getenv(variable_llave, "").strip() if variable_llave else "")
        modelo = modelo or modelo_defecto

    repo_prueba = os.getenv("REPO_PRUEBA", "../02_rag_academico").strip()

    return Config(
        llm_proveedor=proveedor,
        llm_modelo=modelo,
        llm_esfuerzo=os.getenv("LLM_ESFUERZO", "").strip() or "medium",
        llm_url_base=url_base,
        llm_api_key=api_key,
        ruta_bd=_ruta(os.getenv("RUTA_BD", "gestor.db")),
        repo_prueba=_ruta(repo_prueba) if repo_prueba else None,
        intervalo_revision_seg=int(os.getenv("INTERVALO_REVISION_SEG", "60")),
        commits_al_registrar=int(os.getenv("COMMITS_AL_REGISTRAR", "5")),
        max_caracteres_diff=int(os.getenv("MAX_CARACTERES_DIFF", "60000")),
    )


config = cargar_config()
