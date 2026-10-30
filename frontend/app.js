"use strict";

// ---------------------------------------------------------------- utilidades

const $vista = document.getElementById("vista");

function esc(valor) {
  return String(valor ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

async function api(ruta, opciones = {}) {
  const resp = await fetch("/api" + ruta, {
    headers: { "Content-Type": "application/json" },
    ...opciones,
  });
  if (resp.status === 204) return null;
  const datos = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    let detalle = datos.detail;
    if (Array.isArray(detalle)) detalle = detalle.map((d) => d.msg).join(", ");
    else if (detalle && typeof detalle === "object") detalle = detalle.mensaje;
    const error = new Error(detalle || `Error ${resp.status}`);
    error.estado = resp.status;
    error.datos = datos.detail;
    throw error;
  }
  return datos;
}

function post(ruta, cuerpo = {}) {
  return api(ruta, { method: "POST", body: JSON.stringify(cuerpo) });
}

// Función que puede refrescar la vista actual sin borrar lo que el usuario está escribiendo
let refrescoSeguro = null;

// Si el usuario cambia de página mientras otra carga, la respuesta vieja se descarta
let navegacion = 0;
class Cancelado extends Error {}
async function apiVista(ruta) {
  const mia = navegacion;
  const datos = await api(ruta);
  if (mia !== navegacion) throw new Cancelado();
  return datos;
}

let temporizadorAviso;
function aviso(texto, error = false) {
  const el = document.getElementById("aviso");
  el.textContent = texto;
  el.className = "aviso" + (error ? " error" : "");
  el.hidden = false;
  clearTimeout(temporizadorAviso);
  temporizadorAviso = setTimeout(() => (el.hidden = true), 4000);
}

function fecha(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return isNaN(d) ? iso : d.toLocaleString("es-MX", { dateStyle: "medium", timeStyle: "short" });
}

const NOMBRES_P = {
  info: "Info", advertencia: "Advertencia", critico: "Crítico",
  buena: "Buena", regular: "Regular", mala: "Mala",
  alta: "Alta", media: "Media", baja: "Baja",
};
function etiqueta(valor) {
  const clase = NOMBRES_P[valor] ? valor : "ninguna";
  return `<span class="etiqueta-p p-${clase}">${esc(NOMBRES_P[valor] || valor || "Sin revisar")}</span>`;
}

function primeraLinea(texto) {
  return (texto || "").split("\n")[0];
}

async function conBoton(boton, accion) {
  const original = boton.textContent;
  boton.disabled = true;
  boton.textContent = "Procesando…";
  try {
    await accion();
  } catch (e) {
    aviso(e.message, true);
  } finally {
    boton.disabled = false;
    boton.textContent = original;
  }
}

// ---------------------------------------------------------------- vistas

async function vistaPanel() {
  const d = await apiVista("/panel");
  const recientes = d.recientes.length
    ? d.recientes
        .map(
          (r) => `<li>
            ${etiqueta(r.prioridad)}
            <div class="cuerpo">
              <a class="titulo" href="#/repo/${r.repo_id}/commit/${r.commit_hash}">${esc(primeraLinea(r.mensaje))}</a>
              <div class="detalle">${esc(r.repo_nombre)} · <span class="mono">${r.commit_hash.slice(0, 7)}</span> · ${esc(r.autor)}</div>
              <div class="detalle">${esc(r.resumen)}</div>
            </div>
          </li>`
        )
        .join("")
    : `<li class="vacio">Aún no hay revisiones.</li>`;

  const repos = d.repos.length
    ? d.repos
        .map(
          (r) => `<li>
            <div class="cuerpo">
              <a class="titulo" href="#/repo/${r.id}">${esc(r.nombre)}</a>
              <div class="detalle">${r.total_revisiones} revisiones · ${r.no_leidas} sin leer</div>
            </div>
            ${r.ultima_prioridad ? etiqueta(r.ultima_prioridad) : ""}
          </li>`
        )
        .join("")
    : `<li class="vacio"><a href="#/repos">Registra tu primer repositorio</a></li>`;

  $vista.innerHTML = `
    <h1>Panel</h1>
    <p class="sub">Actividad reciente y estado de las revisiones con IA.</p>
    <div class="metricas">
      <div class="tarjeta metrica"><div class="valor">${d.total_repos}</div><div class="etiqueta">Repositorios</div></div>
      <div class="tarjeta metrica"><div class="valor">${d.total_revisiones}</div><div class="etiqueta">Commits revisados</div></div>
      <div class="tarjeta metrica"><div class="valor">${d.por_prioridad.critico}</div><div class="etiqueta">Revisiones críticas</div></div>
      <div class="tarjeta metrica"><div class="valor">${d.no_leidas}</div><div class="etiqueta">Notificaciones sin leer</div></div>
    </div>
    <div class="columnas">
      <section class="tarjeta"><h2>Revisiones recientes</h2><ul class="lista">${recientes}</ul></section>
      <section class="tarjeta"><h2>Repositorios</h2><ul class="lista">${repos}</ul></section>
    </div>`;
}

async function vistaRepos() {
  const repos = await apiVista("/repos");
  const filas = repos.length
    ? repos
        .map(
          (r) => `<tr>
            <td><a href="#/repo/${r.id}"><strong>${esc(r.nombre)}</strong></a><div class="detalle mono">${esc(r.ruta)}</div>
              ${r.disponible ? "" : `<span class="etiqueta-p p-critico">Carpeta no encontrada</span>`}</td>
            <td class="num">${r.total_revisiones}</td>
            <td class="num">${r.no_leidas}</td>
            <td>${r.ultima_prioridad ? etiqueta(r.ultima_prioridad) : etiqueta(null)}</td>
            <td class="num">${fecha(r.ultimo_escaneo) || "—"}</td>
          </tr>`
        )
        .join("")
    : `<tr><td colspan="5" class="vacio">No hay repositorios registrados.</td></tr>`;

  $vista.innerHTML = `
    <h1>Repositorios</h1>
    <p class="sub">Registra una carpeta local que sea un repositorio Git. El gestor revisará sus commits con IA.</p>
    <section class="tarjeta">
      <h2>Registrar repositorio</h2>
      <form class="fila" id="form-repo">
        <label>Ruta de la carpeta<input name="ruta" required placeholder="C:\\Users\\...\\02_rag_academico"></label>
        <label>Nombre (opcional)<input name="nombre" placeholder="Se usa el nombre de la carpeta"></label>
        <button class="primario" type="submit">Registrar</button>
      </form>
    </section>
    <section class="tarjeta tabla-scroll">
      <table>
        <thead><tr><th>Repositorio</th><th>Revisiones</th><th>Sin leer</th><th>Última prioridad</th><th>Último escaneo</th></tr></thead>
        <tbody>${filas}</tbody>
      </table>
    </section>`;

  const form = document.getElementById("form-repo");
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const datos = Object.fromEntries(new FormData(form));
    conBoton(form.querySelector("button"), async () => {
      const repo = await api("/repos", { method: "POST", body: JSON.stringify(datos) });
      aviso(`Repositorio "${repo.nombre}" registrado. Revisando sus últimos commits…`);
      location.hash = `#/repo/${repo.id}`;
    });
  });
}

const TEXTO_ESTADO = { M: "modificado", A: "agregado", D: "eliminado", R: "renombrado", C: "copiado", T: "modificado" };

function estadoArchivo(a) {
  if (a.conflicto) return "en conflicto";
  if (a.nuevo) return "nuevo";
  const letra = a.codigo[1] !== "." ? a.codigo[1] : a.codigo[0];
  const texto = TEXTO_ESTADO[letra] || "modificado";
  return a.preparado && a.sin_preparar ? texto + " (parcial)" : texto;
}

async function vistaRepo(id, pestana = "cambios") {
  const [repo, cambios] = await Promise.all([apiVista(`/repos/${id}`), apiVista(`/repos/${id}/cambios`)]);
  const est = cambios.estado;
  const ramas = repo.ramas.map((r) => `<option ${r.actual ? "selected" : ""}>${esc(r.nombre)}</option>`).join("");
  const pendientes = est.archivos.length;
  if (est.en_merge && pestana === "cambios") pestana = "conflictos";

  $vista.innerHTML = `
    <div class="encabezado">
      <div>
        <h1>${esc(repo.nombre)} <span class="etiqueta-p p-ninguna">${esc(est.rama || "sin rama")}</span></h1>
        <p class="sub mono">${esc(repo.ruta)}</p>
      </div>
      <div class="acciones">
        <button id="btn-escanear">Revisar commits nuevos</button>
        <button class="peligro" id="btn-quitar">Quitar del gestor</button>
      </div>
    </div>
    ${barraSincronizacion(cambios)}
    ${est.en_merge ? `<div class="banner">Merge en curso: ${est.conflictos.length ? `${est.conflictos.length} archivo(s) en conflicto` : "conflictos resueltos, falta completarlo"}. <a href="#" data-ir="conflictos">Ir a conflictos</a></div>` : ""}
    <div class="pestanas" role="tablist">
      <button data-p="cambios">Cambios${pendientes ? ` (${pendientes})` : ""}</button>
      <button data-p="commits">Commits</button>
      <button data-p="ramas">Ramas y merge</button>
      ${est.en_merge ? `<button data-p="conflictos">Conflictos (${est.conflictos.length})</button>` : ""}
      <button data-p="archivos">Archivos</button>
      <button data-p="comparar">Comparar ramas</button>
    </div>
    <div class="acciones" id="selector-rama" style="margin-bottom:14px">
      <label>Rama<select id="rama">${ramas || "<option>—</option>"}</select></label>
    </div>
    <div id="contenido-repo"></div>`;

  const $rama = document.getElementById("rama");
  const recargar = (p) => vistaRepo(id, p).catch((e) => aviso(e.message, true));
  const cargar = (p) => {
    pestana = p;
    document.querySelectorAll(".pestanas button").forEach((b) => b.classList.toggle("activo", b.dataset.p === p));
    document.getElementById("selector-rama").hidden = !["commits", "archivos"].includes(p);
    // Solo la lista de commits se refresca sola: en las demás el usuario puede estar escribiendo
    refrescoSeguro = p === "commits" ? () => cargar("commits") : null;
    const destino = document.getElementById("contenido-repo");
    destino.innerHTML = `<p class="vacio">Cargando…</p>`;
    const vistas = {
      cambios: () => pestanaCambios(repo, cambios, destino, recargar),
      commits: () => pestanaCommits(repo, $rama.value, destino),
      ramas: () => pestanaRamas(repo, cambios, destino, recargar),
      conflictos: () => pestanaConflictos(repo, cambios, destino, recargar),
      archivos: () => pestanaArchivos(repo, $rama.value, destino),
      comparar: () => pestanaComparar(repo, $rama.value, destino),
    };
    (vistas[p] || vistas.cambios)().catch((e) => (destino.innerHTML = `<p class="vacio">${esc(e.message)}</p>`));
  };

  document.querySelectorAll(".pestanas button").forEach((b) => b.addEventListener("click", () => cargar(b.dataset.p)));
  document.querySelectorAll("[data-ir]").forEach((a) => a.addEventListener("click", (e) => (e.preventDefault(), cargar(a.dataset.ir))));
  $rama.addEventListener("change", () => cargar(pestana));
  conectarSincronizacion(repo, cambios, recargar, () => pestana);

  document.getElementById("btn-escanear").addEventListener("click", (e) =>
    conBoton(e.target, async () => {
      const r = await post(`/repos/${id}/escanear`);
      aviso(r.en_proceso ? "Ya hay una revisión en curso." : r.revisados ? `Se revisaron ${r.revisados} commit(s).` : "No hay commits nuevos.");
      actualizarContador();
      if (pestana === "commits") cargar("commits");
    })
  );
  document.getElementById("btn-quitar").addEventListener("click", (e) => {
    if (!confirm(`¿Quitar "${repo.nombre}" del gestor? Se borran sus revisiones; los archivos del repositorio no se tocan.`)) return;
    conBoton(e.target, async () => {
      await api(`/repos/${id}`, { method: "DELETE" });
      aviso("Repositorio quitado del gestor.");
      location.hash = "#/repos";
    });
  });

  cargar(pestana);
}

// ---------------------------------------------------------------- sincronización con GitHub

function barraSincronizacion(cambios) {
  const est = cambios.estado;
  const remoto = cambios.remotos[0];
  if (!remoto) {
    return `<section class="tarjeta sync">
      <div><strong>No conectado a GitHub</strong><div class="detalle">Crea un repositorio vacío en GitHub y pega aquí su URL.</div></div>
      <form class="fila-compacta" id="form-remoto">
        <input name="url" required placeholder="https://github.com/usuario/proyecto.git" aria-label="URL del repositorio">
        <button class="primario" type="submit">Conectar</button>
      </form>
    </section>`;
  }
  const situacion = est.upstream
    ? `${est.adelante ? `<strong>${est.adelante}</strong> commit(s) por subir` : "Nada por subir"} · ${est.atras ? `<strong>${est.atras}</strong> por traer` : "nada por traer"}`
    : "Esta rama todavía no está en GitHub";
  return `<section class="tarjeta sync">
      <div>
        <strong>${esc(est.rama || "—")} → ${esc(est.upstream || remoto.nombre)}</strong>
        <div class="detalle mono">${esc(remoto.url)} <a href="#" id="cambiar-remoto">cambiar</a></div>
        <div class="detalle">${situacion}</div>
      </div>
      <div class="acciones">
        <button id="btn-fetch" title="Descarga información del remoto sin cambiar tus archivos">Buscar cambios</button>
        <button id="btn-pull" ${est.upstream ? "" : "disabled"} title="Trae y fusiona los cambios del remoto">Traer cambios (${est.atras})</button>
        <button class="primario" id="btn-push" title="Sube tus commits a GitHub">Subir a GitHub (${est.upstream ? est.adelante : "nueva rama"})</button>
      </div>
    </section>`;
}

function conectarSincronizacion(repo, cambios, recargar, pestanaActual) {
  const base = `/repos/${repo.id}`;
  const form = document.getElementById("form-remoto");
  if (form) {
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      conBoton(form.querySelector("button"), async () => {
        await post(`${base}/remoto`, { nombre: "origin", url: new FormData(form).get("url") });
        aviso("Repositorio conectado. Ya puedes subir tus cambios.");
        recargar(pestanaActual());
      });
    });
    return;
  }
  document.getElementById("cambiar-remoto").addEventListener("click", (e) => {
    e.preventDefault();
    const url = prompt("Nueva URL del repositorio remoto:", cambios.remotos[0].url);
    if (!url) return;
    post(`${base}/remoto`, { nombre: cambios.remotos[0].nombre, url })
      .then(() => (aviso("URL actualizada."), recargar(pestanaActual())))
      .catch((err) => aviso(err.message, true));
  });
  document.getElementById("btn-fetch").addEventListener("click", (e) =>
    conBoton(e.target, async () => {
      const est = await post(`${base}/fetch`);
      aviso(est.atras ? `Hay ${est.atras} commit(s) nuevos en el remoto.` : "No hay cambios nuevos en el remoto.");
      recargar(pestanaActual());
    })
  );
  document.getElementById("btn-pull").addEventListener("click", (e) =>
    conBoton(e.target, async () => {
      const r = await post(`${base}/pull`);
      if (r.conflictos.length) {
        aviso(`Los cambios traídos chocan con los tuyos en ${r.conflictos.length} archivo(s). Resuélvelos en Conflictos.`, true);
        recargar("conflictos");
      } else {
        aviso("Cambios traídos y fusionados.");
        recargar(pestanaActual());
      }
      actualizarContador();
    })
  );
  document.getElementById("btn-push").addEventListener("click", (e) => {
    const est = cambios.estado;
    if (!confirm(`¿Subir la rama "${est.rama}" a ${cambios.remotos[0].url}?`)) return;
    conBoton(e.target, async () => {
      await post(`${base}/push`);
      aviso("Cambios subidos a GitHub.");
      actualizarContador();
      recargar(pestanaActual());
    });
  });
}

// ---------------------------------------------------------------- cambios locales y commit

async function pestanaCambios(repo, cambios, destino, recargar) {
  const base = `/repos/${repo.id}`;
  const est = cambios.estado;
  const prep = cambios.preparados;
  if (est.limpio) {
    destino.innerHTML = `<section class="tarjeta"><p class="vacio">No hay cambios sin confirmar. Todo está guardado en commits.</p></section>`;
    return;
  }
  const filas = est.archivos
    .map(
      (a) => `<tr>
        <td><input type="checkbox" data-archivo="${esc(a.archivo)}" ${a.preparado ? "checked" : ""} ${a.conflicto ? "disabled" : ""} aria-label="Incluir ${esc(a.archivo)}"></td>
        <td class="mono">${esc(a.archivo)}</td>
        <td>${esc(estadoArchivo(a))}</td>
      </tr>`
    )
    .join("");

  const revision = cambios.revision_previa;
  const hallazgos = prep.archivos.length
    ? revision.hallazgos.length
      ? revision.hallazgos.map((h) => `<div class="hallazgo">${etiqueta(h.severidad)}<div class="cuerpo">${esc(h.descripcion)}${h.archivo ? `<div><small class="mono">${esc(h.archivo)}${h.linea ? ":" + h.linea : ""}</small></div>` : ""}</div></div>`).join("")
      : `<p class="detalle">Las reglas no encontraron problemas en los archivos seleccionados.</p>`
    : `<p class="detalle">Selecciona los archivos que quieres incluir en el commit.</p>`;

  destino.innerHTML = `
    <div class="columnas">
      <section class="tarjeta tabla-scroll">
        <div class="encabezado" style="margin-bottom:8px">
          <h2 style="margin:0">${est.archivos.length} archivo(s) con cambios</h2>
          <div class="acciones"><button id="btn-todo">Seleccionar todo</button></div>
        </div>
        <table><thead><tr><th></th><th>Archivo</th><th>Estado</th></tr></thead><tbody>${filas}</tbody></table>
      </section>
      <section class="tarjeta">
        <h2>Nuevo commit</h2>
        <h2 style="font-size:14px">Revisión antes del commit ${prep.archivos.length ? etiqueta(revision.prioridad) : ""}</h2>
        ${hallazgos}
        <form id="form-commit" style="margin-top:14px">
          <label>Mensaje del commit<textarea name="mensaje" rows="4" required placeholder="Describe qué cambió y por qué"></textarea></label>
          <div class="acciones" style="margin-top:10px">
            <button type="button" id="btn-sugerir" ${prep.archivos.length ? "" : "disabled"}>Sugerir con IA</button>
            <button class="primario" type="submit" ${prep.archivos.length ? "" : "disabled"}>Hacer commit (${prep.archivos.length})</button>
          </div>
        </form>
      </section>
    </div>
    ${prep.archivos.length ? `<h2>Cambios seleccionados</h2>${renderDiff(prep.diff, prep.diff_truncado)}` : ""}`;

  destino.querySelectorAll("[data-archivo]").forEach((caja) =>
    caja.addEventListener("change", async () => {
      caja.disabled = true;
      try {
        await post(`${base}/${caja.checked ? "preparar" : "quitar-preparados"}`, { archivos: [caja.dataset.archivo] });
        recargar("cambios");
      } catch (e) {
        aviso(e.message, true);
        caja.disabled = false;
        caja.checked = !caja.checked;
      }
    })
  );
  document.getElementById("btn-todo").addEventListener("click", (e) =>
    conBoton(e.target, async () => {
      await post(`${base}/preparar`, {});
      recargar("cambios");
    })
  );
  const form = document.getElementById("form-commit");
  const $mensaje = form.querySelector("textarea");
  document.getElementById("btn-sugerir").addEventListener("click", (e) =>
    conBoton(e.target, async () => {
      $mensaje.value = (await post(`${base}/sugerir-mensaje`)).mensaje;
    })
  );
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const boton = form.querySelector("button[type=submit]");
    conBoton(boton, async () => {
      try {
        await post(`${base}/commit`, { mensaje: $mensaje.value });
      } catch (err) {
        if (err.estado !== 409) throw err;
        const lista = (err.datos.hallazgos || []).map((h) => `• ${h.archivo || ""}: ${h.descripcion}`).join("\n");
        if (!confirm(`${err.message}\n\n${lista}\n\n¿Hacer el commit de todas formas?`)) return;
        await post(`${base}/commit`, { mensaje: $mensaje.value, forzar: true });
      }
      aviso("Commit creado. La revisión con IA llegará como notificación.");
      recargar("cambios");
    });
  });
}

// ---------------------------------------------------------------- ramas y merge

async function pestanaRamas(repo, cambios, destino, recargar) {
  const base = `/repos/${repo.id}`;
  const est = cambios.estado;
  const otras = repo.ramas.filter((r) => !r.actual);
  const filas = repo.ramas
    .map(
      (r) => `<tr>
        <td><strong>${esc(r.nombre)}</strong> ${r.actual ? `<span class="etiqueta-p p-info">actual</span>` : ""}</td>
        <td>${esc(r.asunto)}<div class="detalle">${fecha(r.fecha)}</div></td>
        <td><div class="acciones">${r.actual ? "" : `<button data-cambiar="${esc(r.nombre)}">Cambiar a esta</button><button class="peligro" data-eliminar="${esc(r.nombre)}">Eliminar</button>`}</div></td>
      </tr>`
    )
    .join("");

  destino.innerHTML = `
    <section class="tarjeta tabla-scroll">
      <h2>Ramas</h2>
      <table><thead><tr><th>Rama</th><th>Último commit</th><th></th></tr></thead><tbody>${filas || `<tr><td colspan="3" class="vacio">Sin ramas</td></tr>`}</tbody></table>
      <form class="fila-compacta" id="form-rama" style="margin-top:14px">
        <input name="nombre" required placeholder="feature/nueva-funcion" aria-label="Nombre de la nueva rama">
        <button type="submit">Crear rama y cambiar a ella</button>
      </form>
    </section>
    <section class="tarjeta">
      <h2>Fusionar otra rama en <span class="mono">${esc(est.rama || "—")}</span></h2>
      ${
        est.en_merge
          ? `<p class="detalle">Hay un merge en curso. Termínalo en la pestaña Conflictos.</p>`
          : otras.length
          ? `<form class="fila-compacta" id="form-merge">
              <select name="rama" aria-label="Rama a fusionar">${otras.map((r) => `<option>${esc(r.nombre)}</option>`).join("")}</select>
              <button type="submit">Revisar antes de fusionar</button>
            </form>
            <div id="vista-merge"></div>`
          : `<p class="detalle">Crea otra rama para poder fusionar.</p>`
      }
    </section>`;

  destino.querySelectorAll("[data-cambiar]").forEach((b) =>
    b.addEventListener("click", () =>
      conBoton(b, async () => {
        await post(`${base}/cambiar-rama`, { nombre: b.dataset.cambiar });
        aviso(`Ahora estás en ${b.dataset.cambiar}.`);
        recargar("ramas");
      })
    )
  );
  destino.querySelectorAll("[data-eliminar]").forEach((b) =>
    b.addEventListener("click", () => {
      if (!confirm(`¿Eliminar la rama "${b.dataset.eliminar}"? Solo se permite si ya está fusionada.`)) return;
      conBoton(b, async () => {
        await post(`${base}/eliminar-rama`, { nombre: b.dataset.eliminar });
        aviso("Rama eliminada.");
        recargar("ramas");
      });
    })
  );
  const formRama = document.getElementById("form-rama");
  formRama.addEventListener("submit", (e) => {
    e.preventDefault();
    conBoton(formRama.querySelector("button"), async () => {
      await post(`${base}/ramas`, { nombre: new FormData(formRama).get("nombre") });
      aviso("Rama creada.");
      recargar("ramas");
    });
  });

  const formMerge = document.getElementById("form-merge");
  if (!formMerge) return;
  formMerge.addEventListener("submit", (e) => {
    e.preventDefault();
    const rama = new FormData(formMerge).get("rama");
    conBoton(formMerge.querySelector("button"), async () => {
      const v = await api(`${base}/merge/previsualizar?rama=${encodeURIComponent(rama)}`);
      const caja = document.getElementById("vista-merge");
      if (v.al_dia) {
        caja.innerHTML = `<p class="detalle" style="margin-top:12px">${esc(est.rama)} ya tiene todos los commits de ${esc(rama)}. No hay nada que fusionar.</p>`;
        return;
      }
      caja.innerHTML = `<div class="hallazgo" style="margin-top:12px">${v.limpio ? etiqueta("buena") : etiqueta("advertencia")}
          <div class="cuerpo">${v.commits} commit(s) de <strong>${esc(rama)}</strong> entrarán en <strong>${esc(est.rama)}</strong>.
          ${v.limpio ? "No hay conflictos." : `Habrá conflictos en: <span class="mono">${v.conflictos.map(esc).join(", ")}</span>. Podrás resolverlos aquí, con ayuda de la IA.`}</div></div>
        <button class="primario" id="btn-fusionar">Fusionar ${esc(rama)}</button>`;
      document.getElementById("btn-fusionar").addEventListener("click", (ev) =>
        conBoton(ev.target, async () => {
          const r = await post(`${base}/merge`, { nombre: rama });
          actualizarContador();
          if (r.conflictos.length) {
            aviso(`Merge con ${r.conflictos.length} conflicto(s). Resuélvelos para terminar.`, true);
            recargar("conflictos");
          } else {
            aviso("Merge completado sin conflictos.");
            recargar("ramas");
          }
        })
      );
    });
  });
}

// ---------------------------------------------------------------- revisor de conflictos

async function pestanaConflictos(repo, cambios, destino, recargar) {
  const base = `/repos/${repo.id}`;
  const est = cambios.estado;
  if (!est.en_merge) {
    destino.innerHTML = `<section class="tarjeta"><p class="vacio">No hay ningún merge en curso.</p></section>`;
    return;
  }
  destino.innerHTML = `
    <section class="tarjeta">
      <div class="encabezado" style="margin-bottom:8px">
        <h2 style="margin:0">${est.conflictos.length ? `${est.conflictos.length} archivo(s) por resolver` : "Todos los conflictos están resueltos"}</h2>
        <div class="acciones">
          <button class="peligro" id="btn-cancelar">Cancelar merge</button>
          <button class="primario" id="btn-completar" ${est.conflictos.length ? "disabled" : ""}>Completar merge</button>
        </div>
      </div>
      <div class="acciones">${est.conflictos.map((a) => `<button data-conflicto="${esc(a)}" class="mono">${esc(a)}</button>`).join("")}</div>
    </section>
    <div id="editor-conflicto"></div>`;

  document.getElementById("btn-cancelar").addEventListener("click", (e) => {
    if (!confirm("¿Cancelar el merge? Los archivos vuelven a como estaban antes de fusionar.")) return;
    conBoton(e.target, async () => {
      await post(`${base}/merge/cancelar`);
      aviso("Merge cancelado.");
      actualizarContador();
      recargar("ramas");
    });
  });
  document.getElementById("btn-completar").addEventListener("click", (e) =>
    conBoton(e.target, async () => {
      await post(`${base}/merge/completar`);
      aviso("Merge completado.");
      actualizarContador();
      recargar("commits");
    })
  );
  const botones = destino.querySelectorAll("[data-conflicto]");
  botones.forEach((b) =>
    b.addEventListener("click", () => {
      botones.forEach((x) => x.classList.toggle("primario", x === b));
      abrirConflicto(base, b.dataset.conflicto, recargar).catch((err) => aviso(err.message, true));
    })
  );
  if (botones.length) botones[0].click();
}

async function abrirConflicto(base, archivo, recargar) {
  const caja = document.getElementById("editor-conflicto");
  caja.innerHTML = `<p class="vacio">Cargando…</p>`;
  const d = await api(`${base}/conflictos/detalle?archivo=${encodeURIComponent(archivo)}`);
  const version = (texto) => (texto === null ? `<p class="detalle">El archivo no existe en esta versión (se eliminó).</p>` : `<pre class="codigo">${esc(texto)}</pre>`);

  caja.innerHTML = `
    <div class="dos-columnas">
      <section class="tarjeta"><h2>Tu rama (actual)</h2>${version(d.nuestra)}
        <button data-usar="nuestra" style="margin-top:10px">Usar esta versión completa</button></section>
      <section class="tarjeta"><h2>Rama que entra${d.rama_otra ? ` · <span class="mono">${esc(d.rama_otra)}</span>` : ""}</h2>${version(d.otra)}
        <button data-usar="otra" style="margin-top:10px">Usar esta versión completa</button></section>
    </div>
    <section class="tarjeta">
      <div class="encabezado" style="margin-bottom:8px">
        <h2 style="margin:0">Resultado: <span class="mono">${esc(archivo)}</span></h2>
        <button id="btn-ia-conflicto">Sugerir resolución con IA</button>
      </div>
      <div id="sugerencia-ia"></div>
      <p class="detalle">Edita el archivo hasta que quede como debe ser y quita los marcadores &lt;&lt;&lt;&lt;&lt;&lt;&lt; ======= &gt;&gt;&gt;&gt;&gt;&gt;&gt;.</p>
      <textarea id="contenido-resuelto" class="editor" spellcheck="false" aria-label="Contenido resuelto">${esc(d.con_marcadores)}</textarea>
      <div class="acciones" style="margin-top:10px"><button class="primario" id="btn-guardar-resolucion">Marcar como resuelto</button></div>
    </section>`;

  const resolver = (cuerpo, boton) =>
    conBoton(boton, async () => {
      const r = await post(`${base}/conflictos/resolver`, { archivo, ...cuerpo });
      aviso(r.pendientes.length ? `Resuelto. Quedan ${r.pendientes.length} archivo(s).` : "Todos los conflictos resueltos. Ya puedes completar el merge.");
      recargar("conflictos");
    });

  caja.querySelectorAll("[data-usar]").forEach((b) => b.addEventListener("click", () => resolver({ usar: b.dataset.usar }, b)));
  document.getElementById("btn-guardar-resolucion").addEventListener("click", (e) =>
    resolver({ contenido: document.getElementById("contenido-resuelto").value }, e.target)
  );
  document.getElementById("btn-ia-conflicto").addEventListener("click", (e) =>
    conBoton(e.target, async () => {
      const s = await post(`${base}/conflictos/sugerir`, { archivo });
      document.getElementById("sugerencia-ia").innerHTML = `
        <div class="hallazgo">${etiqueta(s.confianza)}
          <div class="cuerpo"><strong>Confianza ${esc(s.confianza)}.</strong> ${esc(s.explicacion)}
            ${s.puntos_a_revisar.length ? `<ul>${s.puntos_a_revisar.map((p) => `<li>${esc(p)}</li>`).join("")}</ul>` : ""}
            <div><small>Sugerido por ${esc(s.proveedor)}. Revisa el resultado antes de marcarlo como resuelto.</small></div>
          </div>
        </div>`;
      document.getElementById("contenido-resuelto").value = s.contenido_resuelto;
    })
  );
}

async function pestanaCommits(repo, rama, destino) {
  const commits = await api(`/repos/${repo.id}/commits?limite=100${rama && rama !== "—" ? "&rama=" + encodeURIComponent(rama) : ""}`);
  if (!commits.length) {
    destino.innerHTML = `<p class="vacio">Este repositorio todavía no tiene commits.</p>`;
    return;
  }
  destino.innerHTML = `<section class="tarjeta tabla-scroll"><table>
    <thead><tr><th>Commit</th><th>Mensaje</th><th>Autor</th><th>Fecha</th><th>Revisión IA</th></tr></thead>
    <tbody>${commits
      .map(
        (c) => `<tr>
          <td class="mono"><a href="#/repo/${repo.id}/commit/${c.hash}">${c.hash_corto}</a></td>
          <td>${esc(c.asunto)}</td>
          <td>${esc(c.autor)}</td>
          <td class="num">${fecha(c.fecha)}</td>
          <td>${c.revision ? etiqueta(c.revision.prioridad) : etiqueta(null)}</td>
        </tr>`
      )
      .join("")}</tbody></table></section>`;
}

async function pestanaArchivos(repo, rama, destino) {
  const archivos = await api(`/repos/${repo.id}/arbol${rama && rama !== "—" ? "?rama=" + encodeURIComponent(rama) : ""}`);
  if (!archivos.length) {
    destino.innerHTML = `<p class="vacio">No hay archivos versionados.</p>`;
    return;
  }
  destino.innerHTML = `<section class="tarjeta"><h2>${archivos.length} archivo(s)</h2><div class="arbol">
    ${archivos.map((a) => `<a href="#" data-archivo="${esc(a)}">${esc(a)}</a>`).join("")}</div></section>
    <section class="tarjeta" id="visor" hidden></section>`;

  destino.querySelectorAll("[data-archivo]").forEach((enlace) =>
    enlace.addEventListener("click", async (e) => {
      e.preventDefault();
      const visor = document.getElementById("visor");
      visor.hidden = false;
      visor.innerHTML = `<p class="vacio">Cargando…</p>`;
      try {
        const params = new URLSearchParams({ ruta: enlace.dataset.archivo });
        if (rama && rama !== "—") params.set("rama", rama);
        const a = await api(`/repos/${repo.id}/archivo?${params}`);
        visor.innerHTML = `<h2 class="mono">${esc(a.archivo)}</h2>
          ${a.truncado ? `<p class="sub">Archivo recortado por tamaño.</p>` : ""}
          <pre class="codigo">${esc(a.contenido) || "(archivo vacío)"}</pre>`;
        visor.scrollIntoView({ behavior: "smooth" });
      } catch (err) {
        visor.innerHTML = `<p class="vacio">${esc(err.message)}</p>`;
      }
    })
  );
}

async function pestanaComparar(repo, _rama, destino) {
  const opciones = repo.ramas.map((r) => `<option>${esc(r.nombre)}</option>`).join("");
  destino.innerHTML = `<section class="tarjeta">
      <form class="fila" id="form-comparar">
        <label>Rama base<select name="base">${opciones}</select></label>
        <label>Rama a comparar<select name="comparar">${opciones}</select></label>
        <button class="primario" type="submit">Comparar</button>
      </form>
    </section>
    <div id="resultado-comparar">${repo.ramas.length < 2 ? `<p class="vacio">Crea otra rama para poder comparar.</p>` : ""}</div>`;

  const form = document.getElementById("form-comparar");
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const { base, comparar } = Object.fromEntries(new FormData(form));
    conBoton(form.querySelector("button"), async () => {
      const r = await api(`/repos/${repo.id}/comparar?base=${encodeURIComponent(base)}&comparar=${encodeURIComponent(comparar)}`);
      document.getElementById("resultado-comparar").innerHTML = `
        <section class="tarjeta"><h2>${r.commits.length} commit(s) en ${esc(comparar)} que no están en ${esc(base)}</h2>
          <ul class="lista">${r.commits
            .map((c) => `<li><span class="mono"><a href="#/repo/${repo.id}/commit/${c.hash}">${c.hash_corto}</a></span><div class="cuerpo">${esc(c.asunto)}</div></li>`)
            .join("") || `<li class="vacio">Sin diferencias.</li>`}</ul></section>
        ${renderDiff(r.diff, r.diff_truncado)}`;
    });
  });
}

async function vistaCommit(repoId, hash) {
  const c = await apiVista(`/repos/${repoId}/commits/${hash}`);
  const rev = c.revision;

  const hallazgos = rev && rev.hallazgos.length
    ? rev.hallazgos
        .map(
          (h) => `<div class="hallazgo">${etiqueta(h.severidad)}
            <div class="cuerpo">${esc(h.descripcion)}
              <div><small>${h.archivo ? `<span class="mono">${esc(h.archivo)}${h.linea ? ":" + h.linea : ""}</span> · ` : ""}${h.origen === "ia" ? "Detectado por IA" : "Regla automática"}</small></div>
            </div></div>`
        )
        .join("")
    : `<p class="vacio">Sin hallazgos.</p>`;

  const sugerencias = rev && rev.sugerencias.length
    ? `<h2 style="margin-top:18px">Sugerencias</h2><ul>${rev.sugerencias.map((s) => `<li>${esc(s)}</li>`).join("")}</ul>`
    : "";

  const tarjetaRevision = rev
    ? `<section class="tarjeta">
        <div class="encabezado" style="margin-bottom:12px">
          <h2 style="margin:0">Revisión con IA ${etiqueta(rev.prioridad)}</h2>
          <button id="btn-revisar">Revisar de nuevo</button>
        </div>
        ${rev.estado === "error" ? `<p class="hallazgo">${etiqueta("advertencia")} <span class="cuerpo">La IA no respondió: ${esc(rev.error)}. Se muestran solo las reglas automáticas.</span></p>` : ""}
        <p>${esc(rev.resumen)}</p>
        <p><strong>Mensaje del commit:</strong> ${etiqueta(rev.calidad_mensaje)} ${esc(rev.comentario_mensaje)}</p>
        <h2 style="margin-top:18px">Hallazgos</h2>
        ${hallazgos}
        ${sugerencias}
        <p class="sub" style="margin:14px 0 0">Revisado por ${esc(rev.proveedor)} · ${fecha(rev.creado_en)}</p>
      </section>`
    : `<section class="tarjeta"><div class="encabezado" style="margin:0">
        <p class="sub" style="margin:0">Este commit aún no tiene revisión.</p>
        <button class="primario" id="btn-revisar">Revisar con IA</button></div></section>`;

  $vista.innerHTML = `
    <p class="sub"><a href="#/repo/${repoId}">← Volver al repositorio</a></p>
    <h1>${esc(primeraLinea(c.mensaje))}</h1>
    <p class="sub"><span class="mono">${c.hash}</span> · ${esc(c.autor)} &lt;${esc(c.correo)}&gt; · ${fecha(c.fecha)}</p>
    ${tarjetaRevision}
    <section class="tarjeta tabla-scroll">
      <h2>${c.estadisticas.archivos} archivo(s) · +${c.estadisticas.agregadas} / −${c.estadisticas.eliminadas}</h2>
      <table><thead><tr><th>Archivo</th><th>Estado</th><th>+</th><th>−</th></tr></thead><tbody>
      ${c.archivos.map((a) => `<tr><td class="mono">${esc(a.archivo)}</td><td>${esc(a.estado)}${a.binario ? " (binario)" : ""}</td><td class="num">${a.agregadas}</td><td class="num">${a.eliminadas}</td></tr>`).join("")}
      </tbody></table>
    </section>
    <h2>Cambios</h2>
    ${renderDiff(c.diff, c.diff_truncado)}`;

  document.getElementById("btn-revisar").addEventListener("click", (e) =>
    conBoton(e.target, async () => {
      await api(`/repos/${repoId}/commits/${c.hash}/revisar`, { method: "POST" });
      aviso("Revisión actualizada.");
      actualizarContador();
      vistaCommit(repoId, hash);
    })
  );
}

function renderDiff(diff, truncado) {
  if (!diff) return `<p class="vacio">Sin cambios de texto.</p>`;
  const bloques = [];
  let actual = null;
  for (const linea of diff.split("\n")) {
    if (linea.startsWith("diff --git")) {
      const m = linea.match(/ b\/(.+)$/);
      actual = { archivo: m ? m[1] : linea, lineas: [] };
      bloques.push(actual);
      continue;
    }
    if (!actual || /^(index |--- |\+\+\+ |new file|deleted file|similarity|rename |old mode|new mode)/.test(linea)) continue;
    const clase = linea.startsWith("@@") ? "hunk" : linea.startsWith("+") ? "mas" : linea.startsWith("-") ? "menos" : "";
    actual.lineas.push(`<span class="l ${clase}">${esc(linea) || " "}</span>`);
  }
  return (
    (truncado ? `<p class="sub">El diff es muy grande; se muestra solo una parte.</p>` : "") +
    bloques
      .map((b) => `<div class="diff"><div class="diff-archivo">${esc(b.archivo)}</div><pre>${b.lineas.join("") || '<span class="l hunk">Archivo binario o sin cambios de texto</span>'}</pre></div>`)
      .join("")
  );
}

async function vistaNotificaciones() {
  const lista = await apiVista("/notificaciones");
  $vista.innerHTML = `
    <div class="encabezado">
      <div><h1>Notificaciones</h1><p class="sub">Resultados de las revisiones con IA de cada commit.</p></div>
      <div class="acciones"><button id="btn-todas">Marcar todas como leídas</button></div>
    </div>
    <section class="tarjeta"><ul class="lista">
      ${lista.length
        ? lista
            .map(
              (n) => `<li class="${n.leida ? "" : "no-leida"}">
                ${etiqueta(n.prioridad)}
                <div class="cuerpo">
                  <div class="titulo">${n.commit_hash ? `<a href="#/repo/${n.repo_id}/commit/${n.commit_hash}" data-leer="${n.id}">${esc(n.titulo)}</a>` : esc(n.titulo)}</div>
                  <div class="detalle">${esc(n.mensaje)}</div>
                  <div class="detalle">${fecha(n.creado_en)}</div>
                </div>
                ${n.leida ? "" : `<button data-marcar="${n.id}">Marcar leída</button>`}
              </li>`
            )
            .join("")
        : `<li class="vacio">No hay notificaciones.</li>`}
    </ul></section>`;

  document.getElementById("btn-todas").addEventListener("click", (e) =>
    conBoton(e.target, async () => {
      await api("/notificaciones/leer-todas", { method: "POST" });
      actualizarContador();
      vistaNotificaciones();
    })
  );
  $vista.querySelectorAll("[data-marcar]").forEach((b) =>
    b.addEventListener("click", () =>
      conBoton(b, async () => {
        await api(`/notificaciones/${b.dataset.marcar}/leer`, { method: "POST" });
        actualizarContador();
        vistaNotificaciones();
      })
    )
  );
  $vista.querySelectorAll("[data-leer]").forEach((a) =>
    a.addEventListener("click", () => api(`/notificaciones/${a.dataset.leer}/leer`, { method: "POST" }).then(actualizarContador).catch(() => {}))
  );
}

// ---------------------------------------------------------------- navegación

async function enrutar() {
  navegacion++;
  refrescoSeguro = null;
  const partes = (location.hash || "#/panel").slice(2).split("/");
  const seccion = partes[0] || "panel";
  // El panel y las notificaciones son de solo lectura: se pueden refrescar solos
  if (seccion === "panel" || seccion === "notificaciones" || !seccion) refrescoSeguro = enrutar;
  document.querySelectorAll("[data-nav]").forEach((a) => a.classList.toggle("activo", a.dataset.nav === (seccion === "repo" ? "repos" : seccion)));
  try {
    if (seccion === "repos") await vistaRepos();
    else if (seccion === "repo" && partes[2] === "commit") await vistaCommit(partes[1], partes[3]);
    else if (seccion === "repo") await vistaRepo(partes[1]);
    else if (seccion === "notificaciones") await vistaNotificaciones();
    else await vistaPanel();
  } catch (e) {
    if (e instanceof Cancelado) return;
    $vista.innerHTML = `<h1>No se pudo cargar</h1><p class="sub">${esc(e.message)}</p>`;
  }
}

let ultimasNoLeidas = null;
async function actualizarContador() {
  try {
    const lista = await api("/notificaciones?no_leidas=true&limite=500");
    const el = document.getElementById("contador");
    el.textContent = lista.length;
    el.hidden = lista.length === 0;
    if (ultimasNoLeidas !== null && lista.length > ultimasNoLeidas) {
      aviso(lista[0].titulo);
      if (refrescoSeguro) refrescoSeguro();
    }
    ultimasNoLeidas = lista.length;
  } catch {
    /* el servidor puede estar reiniciándose */
  }
}

async function cargarEstado() {
  try {
    const e = await api("/estado");
    document.getElementById("estado-ia").innerHTML =
      e.proveedor_ia !== "ninguno"
        ? `IA: <strong>${esc(e.nombre_proveedor)}</strong><br><span class="mono">${esc(e.modelo || "sin modelo")}</span><br>Escaneo cada ${e.intervalo_revision_seg} s`
        : `Revisión solo con <strong>reglas</strong><br>Configura un proveedor de IA en config/.env<br>Escaneo cada ${e.intervalo_revision_seg} s`;
  } catch {
    document.getElementById("estado-ia").textContent = "Sin conexión con el servidor";
  }
}

window.addEventListener("hashchange", enrutar);
enrutar();
cargarEstado();
actualizarContador();
setInterval(actualizarContador, 5000);
