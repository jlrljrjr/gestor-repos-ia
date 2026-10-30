# 03 · Gestor de repositorios con IA (Tópicos de IA)

Aplicación web estilo **administrador de repositorios** que usa **Git** como motor de control de versiones.
Revisa cada commit con **IA** y con **reglas automáticas**, genera **notificaciones** por prioridad y permite
trabajar con GitHub desde botones: **commit, push/pull, ramas, merges y resolución de conflictos con ayuda de IA**.

**Repositorio de prueba:** `../02_rag_academico`. Se registra solo la primera vez que arranca el gestor.

## Qué hace

| Función | Detalle |
|---------|---------|
| Repositorios | Registrar carpetas locales con Git; ver ramas, historial, archivos y contenido |
| Cambios y commit | Ver archivos modificados, elegir cuáles incluir, **revisión previa** por reglas y commit. La IA puede **sugerir el mensaje** |
| Bloqueo de secretos | Si lo que vas a confirmar incluye `.env`, llaves o tokens, el commit se detiene y pide confirmación |
| GitHub | Conectar la URL del repositorio, **Buscar cambios** (fetch), **Traer cambios** (pull) y **Subir a GitHub** (push). Nunca usa `--force` |
| Ramas | Crear, cambiar y eliminar (solo si ya está fusionada) |
| Merge | **Vista previa** que avisa de conflictos antes de tocar archivos; merge con un botón |
| Revisor de conflictos | Muestra tu versión y la que entra lado a lado, editor del resultado, "usar esta versión" y **"Sugerir resolución con IA"** (explica el choque, propone el archivo y su nivel de confianza). Cancelar o completar el merge |
| Revisión de commits | Cada commit nuevo (propio, del pull o del merge) se revisa con reglas + IA y genera una notificación |
| Notificaciones y panel | Prioridad Info / Advertencia / Crítico, contador y avisos; también avisa de push, merges y conflictos |

La IA **solo sugiere**: nada se aplica sin que lo confirmes. La prioridad final de una revisión nunca es menor que
la que detectan las reglas (un secreto expuesto siempre es crítico).

## Cómo ejecutarlo

Requisitos: Python 3.11+ y Git instalado.

```powershell
cd 03_gestor_repositorios_ia
python -m venv .venv
.venv\Scripts\python -m pip install -r backend\requirements.txt
.venv\Scripts\python -m uvicorn backend.app.main:app --port 8000
```

Abrir **http://localhost:8000**.

## Elegir la IA (gratis para pruebas)

Copiar `config/.env.example` como `config/.env` y elegir `LLM_PROVEEDOR`:

| Proveedor | Costo | Qué hacer |
|-----------|-------|-----------|
| `ollama` | **Gratis, sin límites, sin internet** | Instalar Ollama, ejecutar `ollama pull llama3.1` y dejar Ollama abierto. Necesita una PC con 8 GB de RAM o más |
| `groq` | **Gratis** con límite diario | Crear llave en console.groq.com y ponerla en `LLM_API_KEY` |
| `gemini` | **Gratis** (modelos Flash) con límite diario | Crear llave en aistudio.google.com |
| `grok` | De pago (a veces con crédito inicial) | Llave en console.x.ai y nombre del modelo en `LLM_MODELO` |
| `anthropic` | De pago | Llave de Claude en `LLM_API_KEY` o `ANTHROPIC_API_KEY` |
| `ninguno` | — | Solo reglas automáticas |

Reiniciar el servidor después de cambiar `.env`. La barra lateral muestra el proveedor activo.
En los planes gratuitos conviene `MAX_CARACTERES_DIFF=15000` para no agotar el límite diario.
Si la IA falla (sin red, límite alcanzado), la revisión se guarda con las reglas y se puede usar "Revisar de nuevo".

## Subir a GitHub desde el gestor

1. Crear un repositorio **vacío** en GitHub (sin README) y copiar su URL.
2. En el gestor, abrir el repositorio y pegar la URL en **"No conectado a GitHub" → Conectar**.
3. Pulsar **Subir a GitHub**. La primera vez Windows abre la ventana de inicio de sesión de GitHub
   (Git Credential Manager). Si no aparece, inicia sesión una vez desde una terminal con `git push`.

El gestor usa el mismo Git y las mismas credenciales que la terminal, así que no entra en conflicto con GitHub:
puedes alternar entre el gestor, la terminal o VS Code sobre el mismo repositorio.

## Pruebas

```powershell
.venv\Scripts\python -m pytest
```

31 pruebas: motor Git, reglas, proveedores de IA (con respuestas simuladas, sin gastar llamadas),
la API completa y el flujo de trabajo contra un remoto local que hace de GitHub
(commit, bloqueo de secretos, push/pull con un compañero, merge con conflicto, cancelar y resolver).

## Estructura

```
03_gestor_repositorios_ia/
├── backend/app/
│   ├── main.py                  # Arranque: API + interfaz + monitor
│   ├── config.py                # Lee config/.env (proveedor de IA, rutas, intervalos)
│   ├── db.py                    # SQLite: repos, revisiones, notificaciones
│   ├── repositorios.py          # Registro de repos y escaneo de commits nuevos
│   ├── monitor.py               # Hilo que escanea periódicamente
│   ├── api/rutas.py             # Repos, commits, revisiones, notificaciones
│   ├── api/operaciones.py       # Cambios, commit, ramas, GitHub, merge y conflictos
│   ├── motor_git/git_cli.py     # Lectura: historial, diffs, archivos
│   ├── motor_git/operaciones.py # Escritura: commit, ramas, push/pull, merge, conflictos
│   ├── revision_ia/
│   │   ├── reglas.py            # Análisis por reglas
│   │   ├── ia.py                # Punto único para cualquier proveedor de IA
│   │   ├── llm.py               # Prompt de revisión y llamada a Claude
│   │   ├── compatible.py        # Groq, Gemini, Ollama, Grok (API compatible con OpenAI)
│   │   ├── asistente.py         # IA para conflictos y mensajes de commit
│   │   └── revisor.py           # Combina reglas + IA, guarda y notifica
│   └── notificaciones/servicio.py
├── frontend/                    # index.html, app.js, estilos.css (sin dependencias)
├── config/.env.example
└── tests/
```

## API principal

Documentación interactiva completa: **http://localhost:8000/docs**.

| Método | Ruta | Uso |
|--------|------|-----|
| GET / POST | `/api/repos` | Listar / registrar (`{"ruta": "...", "nombre": "..."}`) |
| GET | `/api/repos/{id}/cambios` | Archivos modificados, preparados y revisión previa |
| POST | `/api/repos/{id}/preparar`, `/quitar-preparados` | Elegir archivos del commit |
| POST | `/api/repos/{id}/commit` | Commit (`{"mensaje": "...", "forzar": false}`) |
| POST | `/api/repos/{id}/sugerir-mensaje` | Mensaje de commit sugerido por la IA |
| POST | `/api/repos/{id}/remoto`, `/fetch`, `/pull`, `/push` | GitHub |
| POST | `/api/repos/{id}/ramas`, `/cambiar-rama`, `/eliminar-rama` | Ramas |
| GET | `/api/repos/{id}/merge/previsualizar?rama=` | Simula el merge y lista conflictos |
| POST | `/api/repos/{id}/merge`, `/merge/cancelar`, `/merge/completar` | Merge |
| GET | `/api/repos/{id}/conflictos/detalle?archivo=` | Versiones del archivo en conflicto |
| POST | `/api/repos/{id}/conflictos/sugerir`, `/conflictos/resolver` | Sugerencia de la IA / resolver |
| GET | `/api/repos/{id}/commits`, `/commits/{hash}` | Historial y detalle con revisión |
| GET | `/api/notificaciones` | Notificaciones |

## Seguridad

- El servidor escucha solo en `localhost`: no queda expuesto a la red.
- Nunca se usa `push --force` ni se reescribe historial; eliminar ramas solo funciona si ya están fusionadas.
- Ramas, rutas de archivos y URLs se validan; solo se escriben archivos que están en conflicto.
- El contenido de commits y archivos se trata como datos: los prompts piden a la IA ignorar instrucciones escondidas.
- `config/.env` y `gestor.db` no se versionan.
