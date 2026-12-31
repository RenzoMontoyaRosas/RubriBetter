// Interfaz del docente (SPA con rutas #/curso, #/tarea/ID/{rubrica,notas[/EID],descargar})
const API = "/api";
const S = {
  token: leer("ri_token"), docente: JSON.parse(leer("ri_docente") || "null"), ia: "",
  cursos: [], curso: null, tareas: [], tarea: null, entregas: [], rev: null,
  reg: null, regSucio: false,
  edit: null, sucio: false, generando: false, verGuia: false, lote: null, instrucciones: "", nCrit: 4,
};
const NIVELES = [["Excelente", 1], ["Satisfactorio", 0.75], ["En proceso", 0.5], ["Insuficiente", 0]];

// ---- Utilidades
// localStorage puede no estar disponible (modo privado): se ignora el error
function leer(k) { try { return localStorage.getItem(k); } catch { return null; } }
function guardar(k, v) { try { v === null ? localStorage.removeItem(k) : localStorage.setItem(k, v); } catch { } }
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const num = (x) => (x === null || x === undefined ? "—" : String(Math.round(Number(x) * 100) / 100));
const pts = (peso, prop) => num((Number(peso) / 100) * 20 * Number(prop));
const fecha = (iso) => new Date(iso).toLocaleString("es-PE", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const archivoUrl = (ruta) => `${API}${ruta}?t=${encodeURIComponent(S.token)}`;
const mmss = (s) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
// Asigna un valor en una ruta con puntos ("0.evaluaciones.2.peso") dentro de obj
function asignar(obj, ruta, v) {
  const p = ruta.split("."), ult = p.pop();
  p.reduce((o, k) => o[k], obj)[ult] = v;
}

async function api(ruta, op = {}) {
  const init = { ...op, headers: { Authorization: `Bearer ${S.token || ""}`, ...(op.headers || {}) } };
  if (init.body && !(init.body instanceof FormData)) { init.headers["Content-Type"] = "application/json"; init.body = JSON.stringify(init.body); }
  const r = await fetch(API + ruta, init);
  if (r.status === 401 && S.token) { salir(); throw new Error("Tu sesión expiró."); }
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : (d.detail || []).map((e) => e.msg).join(" · ") || r.statusText);
  return d;
}

function aviso(msg, error = false) {
  const a = document.createElement("div");
  a.className = "aviso" + (error ? " error" : "");
  a.textContent = msg;
  document.body.appendChild(a);
  setTimeout(() => a.remove(), error ? 6000 : 3500);
}

function modal(html) {
  const f = document.createElement("div");
  f.className = "fondo";
  f.innerHTML = `<div class="card modal">${html}</div>`;
  f.onclick = (e) => { if (e.target === f || e.target.closest("[data-cerrar]")) f.remove(); };
  document.body.appendChild(f);
  f.querySelector("input, textarea")?.focus();
  return f;
}

function salir() {
  Object.assign(S, { token: null, docente: null, cursos: [], curso: null });
  guardar("ri_token", null); guardar("ri_docente", null);
  location.hash = "";
  pintarLogin();
}

// ---- Íconos (SVG en línea, sin librerías)
const ICONOS = {
  mas: '<path d="M12 5v14M5 12h14"/>',
  basura: '<path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6M10 11v6M14 11v6"/>',
  chispa: '<path d="M12 3l1.9 5.6L19.5 10l-5.6 1.9L12 17.5l-1.9-5.6L4.5 10l5.6-1.4z"/><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8z"/>',
  check: '<path d="M20 6L9 17l-5-5"/>',
  checkc: '<circle cx="12" cy="12" r="9"/><path d="M8.5 12.5l2.5 2.5 4.5-5"/>',
  guardar: '<path d="M5 3h11l3 3v15H5z"/><path d="M8 3v5h7V3M8 21v-7h8v7"/>',
  bajar: '<path d="M12 4v11M7 10l5 5 5-5M5 20h14"/>',
  ojo: '<path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
  lapiz: '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M13.5 6.5l4 4"/>',
  recargar: '<path d="M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7"/>',
  deshacer: '<path d="M9 14L4 9l5-5"/><path d="M4 9h11a5 5 0 0 1 0 10h-3"/>',
  portapapeles: '<rect x="6" y="4" width="12" height="17" rx="2"/><path d="M9 4V2.5h6V4M9 10h6M9 14h6"/>',
  tabla: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 10h18M9 10v10M15 10v10"/>',
  menu: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/>',
  sol: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
  luna: '<path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z"/>',
  salir: '<path d="M15 4h4v16h-4M10 8l-4 4 4 4M6 12h11"/>',
  libro: '<path d="M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2z"/><path d="M4 19V5M8 7h7"/>',
  libros: '<path d="M4 4h4v16H4zM10 4h4v16h-4z"/><path d="M16 5l3.5-1 2.5 15.5-3.5 1z"/>',
  doc: '<path d="M6 2h9l5 5v15H6z"/><path d="M14 2v6h6M9 13h7M9 17h5"/>',
  flecha: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  chev: '<path d="M9 6l6 6-6 6"/>',
  buscar: '<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/>',
  subir: '<path d="M12 20V9M7 14l5-5 5 5M5 4h14"/>',
  puntos: '<circle cx="5" cy="12" r="1.3"/><circle cx="12" cy="12" r="1.3"/><circle cx="19" cy="12" r="1.3"/>',
};
// Menú «⋯» con acciones poco frecuentes (eliminar), para no llenar la cabecera de botones
const masOpciones = (items) => `<details class="mas-opc"><summary class="btn-ico" title="Más opciones" aria-label="Más opciones">${ic("puntos")}</summary><div class="menu">${items}</div></details>`;
const ic = (n, cls = "") => `<svg class="i ${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONOS[n] || ""}</svg>`;

// ---- Tema claro / oscuro (se guarda en el navegador)
const temaActual = () => document.documentElement.dataset.theme === "dark" ? "dark" : "light";
const botonTema = (id = "tema") => `<button class="btn-ico" id="${id}" type="button" title="${temaActual() === "dark" ? "Cambiar a modo claro" : "Cambiar a modo oscuro"}">${ic(temaActual() === "dark" ? "sol" : "luna")}</button>`;
const temaMenuHtml = () => `${ic(temaActual() === "dark" ? "sol" : "luna")}${temaActual() === "dark" ? "Modo claro" : "Modo oscuro"}`;
function cambiarTema() {
  const t = temaActual() === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = t;
  guardar("ri_tema", t);
  document.querySelectorAll("#tema, #temaLogin").forEach((b) => { b.outerHTML = botonTema(b.id); });
  document.querySelectorAll("#tema, #temaLogin").forEach((b) => { b.onclick = cambiarTema; });
}
matchMedia("(prefers-color-scheme: dark)").addEventListener?.("change", (e) => {
  if (leer("ri_tema")) return;                  // el docente ya eligió: no se cambia solo
  document.documentElement.dataset.theme = e.matches ? "dark" : "light";
});

// ---- Login / registro
function pintarLogin(modo = "login") {
  document.getElementById("app").innerHTML = `<div class="login">
    <section class="login-arte">
      <div class="marca"><img class="logo" src="favicon.svg" alt=""><span class="marca-txt"><b>RubriBetter</b><small>Evaluación docente</small></span></div>
      <h2>Califica con más criterio y en menos tiempo.</h2>
      <p>Sube la guía y la IA arma la rúbrica. Sube los trabajos y revisa la nota que propone por criterio. Tú confirmas y descargas el registro en Excel.</p>
      <div class="muestra" aria-hidden="true"><table>
        <thead><tr><th>Criterio</th><th>Excelente</th><th>Satisfactorio</th><th>En proceso</th><th>Insuficiente</th></tr></thead>
        <tbody><tr><td>Análisis del caso</td><td>8 pts</td><td class="sel">6 pts</td><td>4 pts</td><td>0 pts</td></tr>
          <tr><td>Propuesta de procesos</td><td class="sel">7 pts</td><td>5,25 pts</td><td>3,5 pts</td><td>0 pts</td></tr>
          <tr><td>Redacción y fuentes</td><td>5 pts</td><td>3,75 pts</td><td class="sel">2,5 pts</td><td>0 pts</td></tr></tbody>
        <tfoot><tr><td colspan="5"><div class="total">Nota propuesta, pendiente de tu revisión<b>15,5 <small>/ 20</small></b></div></td></tr></tfoot>
      </table></div>
      <div class="login-lema">Universidad Católica de Santa María, Escuela de Ingeniería de Sistemas</div>
    </section>
    <section class="login-form">
      <div class="login-tema">${botonTema("temaLogin")}</div>
      <form class="card" id="f">
        <div><h1>${modo === "login" ? "Bienvenido" : "Crea tu cuenta"}</h1>
          <p class="muted" style="margin:4px 0 0">${modo === "login" ? "Ingresa con tu cuenta de docente." : "Solo para docentes."}</p></div>
        <div class="tabs"><button type="button" data-m="login" class="${modo === "login" ? "on" : ""}">Ingresar</button>
          <button type="button" data-m="registro" class="${modo === "registro" ? "on" : ""}">Crear cuenta</button></div>
        ${modo === "registro" ? '<label class="campo">Nombres y apellidos<input type="text" id="nombres" required minlength="3"></label>' : ""}
        <label class="campo">Correo<input type="email" id="correo" required value="${modo === "login" ? "docente@ucsm.edu.pe" : ""}"></label>
        <label class="campo">Contraseña<input type="password" id="clave" required minlength="6"></label>
        <button class="btn prim" style="min-height:44px">${modo === "login" ? "Ingresar" : "Crear cuenta de docente"}</button>
        ${modo === "login" ? '<p class="muted" style="margin:0;font-size:13px;text-align:center">Cuenta de prueba: docente@ucsm.edu.pe · docente123</p>' : ""}
      </form>
    </section></div>`;
  $("#temaLogin").onclick = cambiarTema;
  document.querySelectorAll("[data-m]").forEach((b) => b.onclick = () => pintarLogin(b.dataset.m));
  $("#f").onsubmit = async (e) => {
    e.preventDefault();
    const body = { correo: $("#correo").value, clave: $("#clave").value };
    if (modo === "registro") body.nombres = $("#nombres").value;
    try {
      const r = await api(modo === "login" ? "/login" : "/registro", { method: "POST", body });
      S.token = r.token; S.docente = r.docente;
      guardar("ri_token", r.token); guardar("ri_docente", JSON.stringify(r.docente));
      location.hash = "";
      await ruta();
    } catch (err) { aviso(err.message, true); }
  };
}

// ---- Estructura general: barra lateral + barra superior
function cursoActivoId() {
  const [, vista, id] = location.hash.split("/");
  if (vista === "tarea") return S.tarea?.curso_id;
  if (vista === "curso") return Number(id);
  return S.curso?.id;
}

function shell(contenido) {
  const nombre = (S.docente?.nombres || "Docente").trim();
  const iniciales = nombre.split(/\s+/).slice(0, 2).map((p) => p[0] || "").join("").toUpperCase() || "D";
  const activo = cursoActivoId();
  document.getElementById("app").innerHTML = `<div class="app${leer("ri_sin_lat") === "1" ? " sin-lat" : ""}">
    <aside class="lateral" aria-label="Menú">
      <a class="marca" href="#" title="Inicio"><img class="logo" src="favicon.svg" alt=""><span class="marca-txt"><b>RubriBetter</b><small>Evaluación docente</small></span></a>
      <div class="lat-bloque">
        <div class="lat-tit">${ic("libros")}Mis cursos<span class="num">${S.cursos.length}</span></div>
        ${S.cursos.length > 3 ? `<label class="lat-buscar">${ic("buscar")}<input type="search" id="latBuscar" placeholder="Buscar curso" aria-label="Buscar curso"></label>` : ""}
        <nav class="cursos" id="latCursos">${S.cursos.map((c) => `<a href="#/curso/${c.id}" class="${activo === c.id ? "on" : ""}">
            ${ic(activo === c.id ? "check" : "libro", "ic")}<span>${esc(c.nombre)}<small>${esc([c.codigo, c.periodo].filter(Boolean).join(" · ") || `${c.tareas} tarea(s)`)}</small></span></a>`).join("")
          || '<p class="lat-vacio">Aún no tienes cursos.</p>'}</nav>
        <button class="lat-nuevo" id="nuevoCurso" type="button">${ic("mas")}Nuevo curso</button>
      </div>
      <div class="lat-pie">Los Proyectados · UCSM · 2026-II</div>
    </aside>
    <div class="velo" id="velo"></div>
    <div class="area">
      <header class="topbar">
        <button class="btn-ico" id="latToggle" type="button" title="Mostrar u ocultar el menú">${ic("menu")}</button>
        <div class="top-hola">Hola, ${esc(nombre.split(/\s+/)[0])}</div>
        <span class="esp"></span>
        ${botonTema()}
        <div class="menu-u" id="menuU">
          <button class="avatar" id="avatar" type="button" title="Tu cuenta">${esc(iniciales)}</button>
          <div class="menu" role="menu">
            <div class="menu-quien"><b>${esc(nombre)}</b>${esc(S.docente?.correo)}</div>
            <button type="button" id="temaMenu">${temaMenuHtml()}</button>
            <button type="button" class="rojo" id="salir">${ic("salir")}Cerrar sesión</button>
          </div>
        </div>
      </header>
      <main class="principal">${contenido}</main>
    </div></div>`;
  const app = $(".app");
  $("#salir").onclick = salir;
  $("#nuevoCurso").onclick = nuevoCurso;
  $("#tema").onclick = cambiarTema;
  $("#temaMenu").onclick = () => { cambiarTema(); $("#menuU").classList.remove("abierto"); shellTemaMenu(); };
  $("#avatar").onclick = (e) => { e.stopPropagation(); $("#menuU").classList.toggle("abierto"); };
  $("#latToggle").onclick = () => {
    if (matchMedia("(max-width: 1100px)").matches) return app.classList.toggle("lat-movil");
    app.classList.toggle("sin-lat");
    guardar("ri_sin_lat", app.classList.contains("sin-lat") ? "1" : null);
  };
  $("#velo").onclick = () => app.classList.remove("lat-movil");
  $("#latBuscar")?.addEventListener("input", (e) => {
    const q = e.target.value.trim().toLowerCase();
    document.querySelectorAll("#latCursos a").forEach((a) => { a.style.display = a.textContent.toLowerCase().includes(q) ? "" : "none"; });
  });
}
function shellTemaMenu() {
  const b = $("#temaMenu");
  if (b) b.innerHTML = temaMenuHtml();
}
document.addEventListener("click", (e) => { if (!e.target.closest("#menuU")) $("#menuU")?.classList.remove("abierto"); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape") { $("#menuU")?.classList.remove("abierto"); $(".app")?.classList.remove("lat-movil"); document.querySelectorAll("details.mas-opc[open]").forEach((d) => { d.open = false; }); } });
document.addEventListener("click", (e) => document.querySelectorAll("details.mas-opc[open]").forEach((d) => { if (!d.contains(e.target) || e.target.closest(".menu button")) d.open = false; }));

function nuevoCurso() {
  const f = modal(`<h2>Nuevo curso</h2>
    <label class="campo">Nombre<input type="text" id="cNom" placeholder="Innovación y Emprendedurismo"></label>
    <div class="fila" style="flex-wrap:nowrap"><label class="campo" style="flex:1">Código / sección<input type="text" id="cCod" placeholder="IE-04"></label>
      <label class="campo" style="flex:1">Periodo<input type="text" id="cPer" placeholder="2026-II"></label></div>
    <div class="fila" style="justify-content:flex-end"><button class="btn" data-cerrar>Cancelar</button><button class="btn prim" id="ok">Crear curso</button></div>`);
  f.querySelector("#ok").onclick = async () => {
    try {
      const c = await api("/cursos", { method: "POST", body: { nombre: $("#cNom").value, codigo: $("#cCod").value || null, periodo: $("#cPer").value || null } });
      f.remove();
      S.cursos = await api("/cursos");
      location.hash = `#/curso/${c.id}`;
    } catch (e) { aviso(e.message, true); }
  };
}

// ---- Curso: lista de tareas
async function vistaCurso(id) {
  S.curso = S.cursos.find((c) => c.id === id) || S.cursos[0] || null;
  if (!S.curso) {
    return shell(`<div class="card vacio"><h2 style="margin-bottom:8px">Bienvenido</h2>
      Crea tu primer curso para empezar a generar rúbricas con IA.<br><br><button class="btn prim" id="primero">${ic("mas")}Crear curso</button></div>`),
      ($("#primero").onclick = nuevoCurso);
  }
  S.tareas = await api(`/cursos/${S.curso.id}/tareas`);
  const chipRub = (t) => t.rubrica === "PUBLICADA" ? '<span class="chip ok">Rúbrica publicada</span>'
    : t.rubrica ? '<span class="chip warn">Rúbrica en borrador</span>' : '<span class="chip">Sin rúbrica</span>';
  shell(`<div class="cab"><div><div class="migas">Mis cursos</div><h1>${esc(S.curso.nombre)}</h1>
      <div class="muted">${esc([S.curso.codigo, S.curso.periodo].filter(Boolean).join(" · ") || "Curso")} · ${S.tareas.length} tarea(s)</div></div>
      <div class="acciones"><button class="btn prim" id="nuevaTarea">${ic("mas")}Nueva tarea</button>
        ${masOpciones(`<button type="button" class="rojo" id="borrarCurso">${ic("basura")}Eliminar curso</button>`)}</div></div>
    <div class="tareas">${S.tareas.map((t) => `<a class="card tarea" href="#/tarea/${t.id}/rubrica">
        <h2>${esc(t.titulo)}</h2>
        <div class="fila">${chipRub(t)}${t.guia_nombre ? "" : '<span class="chip mal">Falta la guía PDF</span>'}</div>
        <div class="muted" style="font-size:13px">${t.entregas} trabajo(s) · ${t.confirmadas} nota(s) confirmada(s)</div>
</a>`).join("")}
      <button class="tarea-nueva" id="nuevaTarea2" type="button">${ic("mas")}${S.tareas.length ? "Nueva tarea" : "Crea la primera tarea y sube su guía en PDF"}</button></div>`);
  $("#nuevaTarea2").onclick = nuevaTarea;
  $("#nuevaTarea").onclick = nuevaTarea;
  $("#borrarCurso").onclick = () => confirmar(`¿Eliminar el curso «${S.curso.nombre}» con todas sus tareas, rúbricas y notas?`, async () => {
    await api(`/cursos/${S.curso.id}`, { method: "DELETE" });
    S.cursos = await api("/cursos");
    location.hash = "";
    ruta();
  });
}

function confirmar(texto, accion, boton = "Eliminar") {
  const f = modal(`<h2>Confirmar</h2><p style="margin:0">${esc(texto)}</p>
    <div class="fila" style="justify-content:flex-end"><button class="btn" data-cerrar>Cancelar</button><button class="btn ${/Eliminar|Quitar|Borrar/.test(boton) ? "rojo" : "prim"}" id="si">${boton}</button></div>`);
  f.querySelector("#si").onclick = async () => { f.remove(); try { await accion(); } catch (e) { aviso(e.message, true); } };
}

function nuevaTarea() {
  const f = modal(`<h2>Nueva tarea</h2>
    <label class="campo">Guía de la actividad (PDF)<input type="file" id="tPdf" accept=".pdf"></label>
    <p class="muted" style="margin:0;font-size:13px">El título de la tarea se toma de la guía, y la IA la leerá para proponer la rúbrica.</p>
    <div class="fila" style="justify-content:flex-end"><button class="btn" data-cerrar>Cancelar</button><button class="btn prim" id="ok">Crear tarea</button></div>`);
  f.querySelector("#ok").onclick = async (e) => {
    const fd = new FormData();
    if (!$("#tPdf").files[0]) return aviso("Sube la guía en PDF.", true);
    fd.append("guia", $("#tPdf").files[0]);
    e.target.disabled = true;
    e.target.textContent = "Leyendo la guía…";
    try {
      const t = await api(`/cursos/${S.curso.id}/tareas`, { method: "POST", body: fd });
      f.remove();
      location.hash = `#/tarea/${t.id}/rubrica`;
      aviso(t.titulo ? `Tarea creada: ${t.titulo}` : "Tarea creada.");
    } catch (err) { aviso(err.message, true); e.target.disabled = false; e.target.textContent = "Crear tarea"; }
  };
}

// ---- Tarea: cabecera común
function cabTarea(sub) {
  const t = S.tarea;
  const paso = (n, s, txt) => `<a href="#/tarea/${t.id}/${s}" class="${sub === s ? "on" : ""}"><span class="paso">${n}</span>${txt}</a>`;
  return `<div class="cab"><div><div class="migas"><a href="#/curso/${t.curso_id}">${esc(t.curso)}</a> › Tarea</div><h1>${esc(t.titulo)}</h1></div>
      <div class="acciones">${masOpciones(`<button type="button" class="rojo" id="borrarTarea">${ic("basura")}Eliminar tarea</button>`)}</div></div>
    <nav class="subtabs">${paso(1, "rubrica", "Guía y rúbrica")}${ic("chev", "flecha")}${paso(2, "notas", "Calificar trabajos")}${ic("chev", "flecha")}${paso(3, "descargar", "Descargar notas")}</nav>`;
}

function enlazarCabTarea() {
  $("#borrarTarea").onclick = () => confirmar(`¿Eliminar la tarea «${S.tarea.titulo}» con su rúbrica y notas?`, async () => {
    await api(`/tareas/${S.tarea.id}`, { method: "DELETE" });
    location.hash = `#/curso/${S.tarea.curso_id}`;
  });
}

// ---- 1 · Guía y rúbrica
// Reparte 100 % en múltiplos de 5 (mínimo 5) respetando las proporciones, igual que el servidor
function pesosDe5(pesos) {
  const total = pesos.reduce((a, b) => a + b, 0) || 1;
  const ideal = pesos.map((p) => (p * 20) / total);
  const base = ideal.map((u) => Math.max(1, Math.floor(u)));
  const suma20 = () => base.reduce((a, b) => a + b, 0);
  while (suma20() > 20) { let i = -1; base.forEach((b, k) => { if (b > 1 && (i < 0 || b - ideal[k] > base[i] - ideal[i])) i = k; }); base[i]--; }
  while (suma20() < 20) { let i = 0; base.forEach((b, k) => { if (ideal[k] - b > ideal[i] - base[i]) i = k; }); base[i]++; }
  return base.map((b) => b * 5);
}
const nivelesModelo = (ns) => ns.map((n) => ({ nombre: n.nombre, proporcion: Number(n.proporcion), descriptor: n.descriptor }));
const aModelo = (r) => {
  const crs = r.criterios.map((c) => ({ nombre: c.nombre, descripcion: c.descripcion || "", peso: Number(c.peso),
    niveles: nivelesModelo(c.niveles) }));
  if (crs.some((c) => c.peso % 5)) pesosDe5(crs.map((c) => c.peso)).forEach((p, i) => { crs[i].peso = p; S.sucio = true; });
  return crs;
};
const estadoPesos = () => {
  const s = suma(), mal = S.edit.filter((c) => Number(c.peso) % 5 || Number(c.peso) < 5);
  if (mal.length) return { ok: false, txt: `Pesos: usa múltiplos de 5 %` };
  return Math.abs(s - 100) < 0.01 ? { ok: true, txt: "Pesos: 100 %" } : { ok: false, txt: `Pesos: ${s} % ≠ 100` };
};
const criterioNuevo = (peso = 25) => ({ nombre: "Nuevo criterio", descripcion: "", peso,
  niveles: NIVELES.map(([nombre, proporcion]) => ({ nombre, proporcion, descriptor: "" })) });
const suma = () => Math.round(S.edit.reduce((a, c) => a + (Number(c.peso) || 0), 0) * 100) / 100;

function gridLectura(r, o = {}) {
  const cab = r.criterios[0]?.niveles || [];
  const filas = r.criterios.map((c) => {
    const elegido = o.sel?.[c.id];
    const celdas = c.niveles.map((n, i) => `<td class="${o.clic ? "clic" : ""} ${elegido === n.id ? "sel" : ""}" ${o.clic ? `data-cr="${c.id}" data-nv="${n.id}"` : ""}>
        ${cab[i]?.nombre !== n.nombre ? `<b>${esc(n.nombre)}</b><br>` : ""}<span class="pts">${pts(c.peso, n.proporcion)} pts</span>
        <div class="desc">${esc(n.descriptor)}</div></td>`).join("");
    return `<tr><td class="crit"><b>${esc(c.nombre)}</b><small>${esc(c.descripcion)}</small><small>Peso ${num(c.peso)} %</small></td>${celdas}</tr>${o.fila ? o.fila(c) : ""}`;
  }).join("");
  return `<div style="overflow-x:auto"><table class="rub"><thead><tr><th>Criterio</th>${cab.map((n) => `<th>${esc(n.nombre)}</th>`).join("")}</tr></thead>
    <tbody>${filas}</tbody></table></div>`;
}

function gridEdicion() {
  const cab = S.edit[0]?.niveles || [];
  const filas = S.edit.map((c, i) => `<tr><td class="crit">
      <input type="text" data-i="${i}" data-c="nombre" value="${esc(c.nombre)}" maxlength="180" aria-label="Nombre del criterio">
      <textarea rows="2" data-i="${i}" data-c="descripcion" placeholder="Qué se evalúa" style="margin-top:6px">${esc(c.descripcion)}</textarea>
      <div class="peso">Peso <input type="number" min="5" max="100" step="5" data-i="${i}" data-c="peso" value="${c.peso}"> %
        <span class="esp"></span><button class="btn link peligro" data-quitar="${i}" style="color:var(--mal)">Quitar</button></div>
      <button class="btn chico" data-regen="${i}" style="margin-top:8px">Regenerar con IA</button></td>
    ${c.niveles.map((n, k) => `<td><span class="pts" data-pts="${i}-${k}">${pts(c.peso, n.proporcion)} pts</span>
      <textarea rows="4" data-i="${i}" data-n="${k}" placeholder="Descriptor de ${esc(n.nombre)}">${esc(n.descriptor)}</textarea></td>`).join("")}</tr>`).join("");
  return `<div style="overflow-x:auto"><table class="rub"><thead><tr><th>Criterio</th>${cab.map((n) => `<th>${esc(n.nombre)} · ${n.proporcion * 100}%</th>`).join("")}</tr></thead>
    <tbody>${filas}</tbody></table></div>`;
}

function vistaRubrica() {
  const t = S.tarea, r = t.rubrica;
  const publicada = r?.estado === "PUBLICADA";
  if (!S.edit && r && !publicada) S.edit = aModelo(r);
  const guia = t.guia_nombre ? `<div class="pdf"><span class="ico">PDF</span><div><b>${esc(t.guia_nombre)}</b>
        <div class="muted" style="font-size:13px">${t.guia_paginas ?? "?"} pág. · ${t.guia_palabras} palabras leídas</div></div></div>
      ${t.guia_palabras < 30 ? '<span class="chip mal">El PDF casi no tiene texto (¿es escaneado?). La IA necesita texto seleccionable.</span>' : ""}
      <div class="fila"><button class="btn chico" id="verGuia">${S.verGuia ? "Ocultar PDF" : "Ver PDF"}</button>
        <label class="btn chico">Reemplazar<input type="file" id="guiaPdf" accept=".pdf" hidden></label></div>`
    : `<label class="drop" id="drop"><b>Sube la guía de la actividad (PDF)</b><br>Arrástrala aquí o haz clic para elegirla<input type="file" id="guiaPdf" accept=".pdf" hidden></label>`;
  const btnGenerar = `<button class="btn prim" data-generar="imagenes" ${t.guia_nombre && !publicada ? "" : "disabled"} data-tip="${publicada ? "Despublica la rúbrica para regenerarla" : TIP.imagenes}">${r ? "Regenerar" : "Generar"} con IA</button>`;
  const word = `<a class="btn" data-word href="${archivoUrl(`/tareas/${t.id}/rubrica.docx`)}" data-tip="Para adjuntarla a la guía o imprimirla">${ic("bajar")}Word</a>`;
  const ia =`<h2 style="font-size:17px">Generar rúbrica con IA</h2>
    <p class="muted" style="margin:0;font-size:14px">Lee la guía completa y propone criterios, pesos y niveles. Después puedes editarla.</p>
    <label class="campo">Indicaciones (opcional)<textarea id="instr" rows="2" placeholder="Ej.: enfatizar el mapa de empatía; incluir citas en formato IEEE">${esc(S.instrucciones)}</textarea></label>
    <div class="fila"><label class="campo" style="width:150px">Criterios<select id="nCrit">${[3, 4, 5, 6].map((n) => `<option ${n === S.nCrit ? "selected" : ""}>${n}</option>`).join("")}</select></label>
      <span class="esp"></span>
      ${S.generando ? '<span class="cargando">La IA está analizando la guía completa (texto, tablas e imágenes)…</span>' : btnGenerar}</div>`;

  let rub;
  if (publicada) {
    rub = `<div class="rub-cab"><h2>Rúbrica</h2><span class="chip ok">Publicada</span>
        <span class="esp"></span>${word}<button class="btn" id="despublicar" data-tip="Vuelve a borrador para editarla">${ic("lapiz")}Editar</button></div>${gridLectura(r)}`;
  } else if (S.edit) {
    const ep = estadoPesos();
    rub = `<div class="rub-cab"><h2>Rúbrica</h2><span class="chip warn">Borrador${S.sucio ? " · cambios sin guardar" : ""}</span>
        <span class="esp"></span>
        <span class="suma chip ${ep.ok ? "ok" : "mal"}" id="suma">${ep.txt}</span></div>
      ${gridEdicion()}
      <div class="fila" style="margin-top:12px"><button class="btn" id="agregar">${ic("mas")}Agregar criterio</button><span class="esp"></span>
        ${r ? word : '<button class="btn" id="cancelar">Cancelar</button>'}
        <button class="btn" id="guardarRub">Guardar borrador</button><button class="btn ok" id="publicar">Publicar rúbrica</button></div>`;
  } else {
    rub = `<div class="card vacio">Aún no hay rúbrica. ${t.guia_nombre ? "Usa <b>Generar con IA</b>" : "Sube la guía y usa <b>Generar con IA</b>"}
      o <button class="btn link" id="manual">créala manualmente</button>.</div>`;
  }
  shell(`${cabTarea("rubrica")}
    <div class="dos"><section class="card guia">${guia}</section><section class="card ia" ${publicada ? "hidden" : ""}>${ia}</section></div>
    ${S.verGuia && t.guia_nombre ? `<iframe class="visor" src="${archivoUrl(`/tareas/${t.id}/guia`)}#view=FitH" title="Guía" style="margin-bottom:20px"></iframe>` : ""}
    <section id="rubrica">${rub}</section>`);
  enlazarCabTarea();
  enlazarRubrica();
}

function enlazarRubrica() {
  const t = S.tarea;
  const subir = async (file) => {
    if (!file) return;
    const fd = new FormData(); fd.append("guia", file);
    try {
      const r = await api(`/tareas/${t.id}/guia`, { method: "POST", body: fd });
      aviso(`Guía cargada: ${r.paginas} pág., ${r.palabras} palabras.`);
      await abrirTarea(t.id, "rubrica");
    } catch (e) { aviso(e.message, true); }
  };
  $("#guiaPdf").onchange = (e) => subir(e.target.files[0]);
  const drop = $("#drop");
  if (drop) {
    drop.ondragover = (e) => { e.preventDefault(); drop.classList.add("sobre"); };
    drop.ondragleave = () => drop.classList.remove("sobre");
    drop.ondrop = (e) => { e.preventDefault(); subir(e.dataTransfer.files[0]); };
  }
  $("#verGuia") && ($("#verGuia").onclick = () => { S.verGuia = !S.verGuia; vistaRubrica(); });
  $("#instr").oninput = (e) => { S.instrucciones = e.target.value; };
  $("#nCrit").onchange = (e) => { S.nCrit = Number(e.target.value); };
  document.querySelectorAll("[data-generar]").forEach((b) => b.onclick = () => generar(b.dataset.generar));
  $("#manual") && ($("#manual").onclick = () => { S.edit = [criterioNuevo(100)]; S.sucio = true; vistaRubrica(); });
  $("#despublicar") && ($("#despublicar").onclick = async () => {
    try { t.rubrica = await api(`/tareas/${t.id}/rubrica/despublicar`, { method: "POST" }); S.edit = null; vistaRubrica(); }
    catch (e) { aviso(e.message, true); }
  });
  if (!S.edit) return;
  const cont = $("#rubrica");
  cont.addEventListener("input", (e) => {
    const el = e.target, c = S.edit[el.dataset.i];
    if (!c) return;
    S.sucio = true;
    if (el.dataset.n !== undefined) c.niveles[el.dataset.n].descriptor = el.value;
    else if (el.dataset.c === "peso") {
      c.peso = Number(el.value);
      c.niveles.forEach((n, k) => { const p = cont.querySelector(`[data-pts="${el.dataset.i}-${k}"]`); if (p) p.textContent = `${pts(c.peso, n.proporcion)} pts`; });
      const ep = estadoPesos();
      $("#suma").className = `suma chip ${ep.ok ? "ok" : "mal"}`; $("#suma").textContent = ep.txt;
    } else c[el.dataset.c] = el.value;
  });
  cont.querySelectorAll("[data-regen]").forEach((b) => b.onclick = () => regenerarCriterio(Number(b.dataset.regen)));
  cont.querySelectorAll("[data-quitar]").forEach((b) => b.onclick = () => {
    if (S.edit.length === 1) return aviso("La rúbrica necesita al menos un criterio.", true);
    S.edit.splice(Number(b.dataset.quitar), 1); S.sucio = true; vistaRubrica();
  });
  $("#agregar").onclick = () => { S.edit.push(criterioNuevo(10)); S.sucio = true; vistaRubrica(); };
  $("#cancelar") && ($("#cancelar").onclick = () => { S.edit = null; S.sucio = false; vistaRubrica(); });
  $("#guardarRub").onclick = () => guardarRubrica(false);
  document.querySelectorAll("[data-word]").forEach((w) => w.onclick = (ev) => {   // el Word sale de la versión guardada
    if (S.sucio) { ev.preventDefault(); aviso("Guarda el borrador primero: el Word se genera con la versión guardada.", true); }
  });
  $("#publicar").onclick = () => guardarRubrica(true);
}

// La IA rehace un solo criterio (el servidor usa el mismo modo con que se generó la rúbrica)
function regenerarCriterio(i) {
  const c = S.edit[i];
  const f = modal(`<h2>Regenerar criterio con IA</h2>
    <p style="margin:0"><b>${esc(c.nombre)}</b> · ${num(c.peso)} %</p>
    <p class="muted" style="margin:0;font-size:13px">Solo se rehace este criterio; el peso se mantiene.</p>
    <label class="campo">Qué quieres cambiar (opcional)<textarea id="rIndic" rows="3" placeholder="Ej.: que los descriptores pidan valores concretos del dashboard; enfocarlo en las conclusiones"></textarea></label>
    <div class="fila" style="justify-content:flex-end"><button class="btn" data-cerrar>Cancelar</button><button class="btn prim" id="ok">Regenerar</button></div>`);
  f.querySelector("#ok").onclick = async (e) => {
    e.target.disabled = true; e.target.textContent = "Generando...";
    try {
      const r = await api(`/tareas/${S.tarea.id}/rubrica/criterio`, { method: "POST", body: {
        criterio: c, otros: S.edit.filter((_, k) => k !== i).map((x) => x.nombre), indicacion: $("#rIndic").value } });
      S.edit[i] = { nombre: r.criterio.nombre, descripcion: r.criterio.descripcion, peso: c.peso,
        niveles: nivelesModelo(r.criterio.niveles) };
      S.sucio = true;
      f.remove();
      vistaRubrica();
      aviso(`Criterio regenerado con ${r.modelo}. Revísalo y guarda el borrador.`);
    } catch (err) { aviso(err.message, true); e.target.disabled = false; e.target.textContent = "Regenerar"; }
  };
}

async function generar(modo = "imagenes") {
  S.generando = modo; vistaRubrica();
  try {
    S.tarea.rubrica = await api(`/tareas/${S.tarea.id}/rubrica/generar`, { method: "POST", body: { instrucciones: S.instrucciones, n_criterios: S.nCrit, modo } });
    S.edit = aModelo(S.tarea.rubrica); S.sucio = false;
    aviso(`Rúbrica generada con ${S.tarea.rubrica.modelo} (${modo === "imagenes" ? "con imágenes" : "solo texto"}). ${analizado(S.tarea.rubrica.analisis)}Revísala, edítala y publícala.`);
  } catch (e) { aviso(e.message, true); }
  S.generando = false; vistaRubrica();
}

async function guardarRubrica(publicar) {
  const ep = estadoPesos();
  if (!ep.ok) return aviso(ep.txt.includes("múltiplos") ? "Los pesos deben ser múltiplos de 5 % (5, 10, 15, 20…)." : `Los pesos suman ${suma()} %: deben sumar 100.`, true);
  try {
    S.tarea.rubrica = await api(`/tareas/${S.tarea.id}/rubrica`, { method: "PUT", body: { criterios: S.edit } });
    if (publicar) S.tarea.rubrica = await api(`/tareas/${S.tarea.id}/rubrica/publicar`, { method: "POST" });
    S.edit = null; S.sucio = false;
    aviso(publicar ? "Rúbrica publicada: ya puedes calificar los trabajos." : "Borrador guardado.");
    vistaRubrica();
  } catch (e) { aviso(e.message, true); }
}

// ---- 2 · Calificar trabajos (la IA lee texto, imágenes y tablas)
const TIP = { texto: "Solo texto", imagenes: "Texto, imágenes y tablas" };
const btnCalificar = (extra = "", clase = "btn chico prim") =>
  `<button class="${clase}" data-modo="imagenes" data-tip="${TIP.imagenes}" ${extra}>Calificar con IA</button>`;
const analizado = (a) => (a ? `Analizado: ${a}. ` : "");
const chipModo = (m) => (m ? ` · ${m === "IMAGENES" ? "con imágenes" : "solo texto"}` : "");
const chipEstado = (e) => (e.estado === "CONFIRMADA" ? '<span class="chip ok">Confirmada</span>'
  : e.estado ? `<span class="chip ia">Propuesta ${e.modelo ? "IA" : "docente"}</span>` : '<span class="chip">Sin calificar</span>');

// ---- Autoría: % de IA de los detectores, estimación por estilo y metadatos del archivo (indicio, no prueba)
const NIVEL_IA = { alto: ["mal", "alta"], medio: ["warn", "media"], bajo: ["ok", "baja"], sin_texto: ["", "sin texto"] };
const chipIA = (pct, nivel) => (pct === null || pct === undefined ? ""
  : `<span class="chip ${(NIVEL_IA[nivel] || NIVEL_IA.bajo)[0]}" data-tip="IA detectada en el texto (indicio, no prueba)">${pct} % IA</span>`);
const fechaHora = (s) => { try { return s ? new Date(s).toLocaleString("es-PE", { dateStyle: "medium", timeStyle: "short" }) : null; } catch { return s; } };
function bloqueAutoria(d) {
  if (!d) return `<details class="autoria"><summary>Autoría y detección de IA <span class="muted" style="font-weight:400">· se analiza al calificar con IA</span></summary></details>`;
  const m = d.metadatos || {}, niv = NIVEL_IA[d.nivel] || NIVEL_IA.bajo;
  const fila = (k, v) => (v === null || v === undefined || v === "" ? "" : `<tr><td>${k}</td><td>${esc(String(v))}</td></tr>`);
  const pal = m.palabras_word || d.palabras;
  const ritmo = m.tiempo_edicion_min > 0 && pal >= 100 ? `${Math.round(pal / m.tiempo_edicion_min)} palabras/min` : null;   // con casi nada de texto no dice nada
  const dets = (d.detectores || []).map((x) => `<tr><td>${esc(x.nombre)}${x.cache ? ' <small class="muted">(guardado)</small>' : ""}</td>
      <td>${"pct_ia" in x ? `<b>${x.pct_ia} %</b> <span class="muted">${esc(x.detalle || "")}</span>` : `<span class="chip mal">${esc(x.error)}</span>`}</td></tr>`).join("");
  const est = d.estilo || {};
  return `<details class="autoria" ${d.nivel !== "bajo" ? "open" : ""}>
    <summary>Autoría y detección de IA ${chipIA(d.pct_ia, d.nivel)}${d.nivel === "sin_texto" ? '<span class="chip">sin texto para analizar</span>'
      : `<span class="chip ${niv[0]}">sospecha ${niv[1]}</span>`}</summary>
    <div class="aut-cuerpo">
      ${d.pct_ia != null ? `<div class="aut-pct"><b>${d.pct_ia} %</b><span class="muted">de IA · ${esc(d.fuente || "")}</span></div>`
        : `<p class="muted" style="margin:0">El trabajo casi no tiene texto (${d.palabras || 0} palabras): los detectores de IA solo analizan texto, no imágenes. Revisa las alertas y los metadatos del archivo.</p>`}
      ${d.aviso ? `<p class="aviso-bib" style="margin:0">${esc(d.aviso)}</p>` : ""}
      ${dets ? `<table class="aut-tabla"><caption>Detectores estadísticos</caption>${dets}</table>` : ""}
      ${d.ia_estimacion ? `<div><div class="aut-tit">Estimación de la IA del sistema: ${d.ia_estimacion.pct_ia} %</div>
        ${d.ia_estimacion.senales?.length ? `<ul class="aut-lista">${d.ia_estimacion.senales.map((s) => `<li>${esc(s)}</li>`).join("")}</ul>` : ""}</div>` : ""}
      ${est.pct_ia != null ? `<div><div class="aut-tit">Análisis de estilo: ${est.pct_ia} %</div>
        ${est.senales?.length ? `<ul class="aut-lista">${est.senales.map((s) => `<li>${esc(s)}</li>`).join("")}</ul>` : '<span class="muted">Sin rasgos típicos de IA.</span>'}</div>` : ""}
      ${d.alertas?.length ? `<div><div class="aut-tit">Alertas del archivo</div><ul class="aut-lista">${d.alertas.map((a) =>
        `<li class="${a.gravedad}"><span class="chip ${a.gravedad === "fuerte" ? "mal" : a.gravedad === "media" ? "warn" : ""}">${a.gravedad}</span> ${esc(a.texto)}</li>`).join("")}</ul></div>` : ""}
      ${m.error ? `<p class="muted" style="margin:0">${esc(m.error)}</p>` : `<table class="aut-tabla"><caption>Metadatos del archivo (${esc(m.tipo || "")})</caption>
        ${fila("Programa", m.programa)}${fila("Autor", m.autor)}${fila("Última modificación por", m.modificado_por)}
        ${fila("Creado", fechaHora(m.creado))}${fila("Modificado", fechaHora(m.modificado))}
        ${fila("Tiempo total de edición", m.tiempo_edicion_min != null ? `${m.tiempo_edicion_min} min` : null)}${fila("Ritmo", ritmo)}
        ${fila("Veces guardado", m.guardados)}${fila("Sesiones de edición", m.sesiones)}
        ${fila("Texto en la sesión principal", m.max_sesion_pct != null ? `${m.max_sesion_pct} %` : null)}
        ${fila("Palabras", pal)}${fila("Páginas", m.paginas)}${fila("Plantilla", m.plantilla)}
        ${fila("Comentarios", m.comentarios || null)}${fila("Control de cambios", m.cambios_marcados || null)}</table>`}
      ${d.oraciones?.length ? `<div><div class="aut-tit">Frases que más suenan a IA</div>${d.oraciones.map((o) =>
        `<blockquote class="aut-frase">${o.pct != null ? `<b>${o.pct} %</b>` : ""}${esc(o.texto)}</blockquote>`).join("")}</div>` : ""}
      <p class="muted aut-nota">Es un indicio, no una prueba: los detectores se equivocan, sobre todo con textos cortos, muy formales o
        de quien no escribe en su idioma nativo. Antes de decidir, conversa con el estudiante o pídele que explique un paso.
        Analizado el ${esc(fechaHora(d.fecha) || "")}.</p>
    </div></details>`;
}

// ---- Nivel de exigencia
const EXIGENCIAS = [
  ["ALTO", "Alto", "Revisión minuciosa y mucho más estricta: verifica que todo tenga sentido (cifras, capturas, conceptos y conclusiones) y también cuenta la ortografía. Tarda más", "alta"],
  ["BAJO", "Bajo", "Todo lo de la guía debe estar hecho, pero perdona errores pequeños (ortografía, tipeo, formato)", "baja"],
];
const exigNorm = (k) => (k === "ALTO" || k === "MUY_ALTO" ? "ALTO" : "BAJO");   // Muy alto y Moderado eran niveles antiguos
const exigencia = (k) => EXIGENCIAS.find((x) => x[0] === exigNorm(k));
const selectorExigencia = () => {
  const actual = exigNorm(S.tarea.exigencia);
  return `<label class="exig" data-tip="${esc(exigencia(actual)[2])}">Nivel de exigencia
    <select id="exig">${EXIGENCIAS.map(([k, n]) => `<option value="${k}" ${k === actual ? "selected" : ""}>${n}</option>`).join("")}</select></label>`;
};
function enlazarExigencia() {
  const s = $("#exig");
  if (!s) return;
  s.onchange = async () => {
    try {
      await api(`/tareas/${S.tarea.id}`, { method: "PATCH", body: { exigencia: s.value } });
      S.tarea.exigencia = s.value;
      s.closest("[data-tip]").dataset.tip = exigencia(s.value)[2];
      aviso(`Nivel de exigencia: ${exigencia(s.value)[1]}. Se aplica a las próximas calificaciones con IA.`);
    } catch (e) { aviso(e.message, true); s.value = exigNorm(S.tarea.exigencia); }
  };
}

// ---- Calificación en vivo (el servidor manda una línea JSON por evento de progreso)
async function calificarEnVivo(eid, modo, panel) {
  if (panel) panel.eid = eid;
  const r = await fetch(`${API}/entregas/${eid}/calificar-ia/en-vivo`, {
    method: "POST", headers: { Authorization: `Bearer ${S.token || ""}`, "Content-Type": "application/json" },
    body: JSON.stringify({ modo, exigencia: exigNorm(S.tarea.exigencia) }),
  });
  if (r.status === 401 && S.token) { salir(); throw new Error("Tu sesión expiró."); }
  if (!r.ok || !r.body) {
    const d = await r.json().catch(() => ({}));
    throw new Error(typeof d.detail === "string" ? d.detail : r.statusText);
  }
  const lector = r.body.getReader(), dec = new TextDecoder();
  let buf = "", res = null;
  for (;;) {
    const { value, done } = await lector.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n")) >= 0) {
      const linea = buf.slice(0, i).trim();
      buf = buf.slice(i + 1);
      if (!linea) continue;
      const ev = JSON.parse(linea);
      panel?.evento(ev);
      if (ev.tipo === "error") throw new Error(ev.mensaje);
      if (ev.tipo === "fin") res = ev.resultado;
    }
  }
  if (!res) throw new Error("La calificación se interrumpió antes de terminar.");
  return res;
}

// Pantallita con el progreso: pasos (partes de texto, lotes de imágenes, decisión final) y nivel elegido por criterio
// Aviso de que terminó una calificación en segundo plano: dentro de la app y, si la pestaña no está a la vista,
// también como notificación del sistema (si el docente dio permiso)
function notificar(titulo, cuerpo, error = false) {
  aviso(`${titulo}${cuerpo ? `: ${cuerpo}` : ""}`, error);
  try {
    if ("Notification" in window && Notification.permission === "granted" && (document.hidden || !document.hasFocus()))
      new Notification(titulo, { body: cuerpo || "", tag: `rb-${Date.now()}` });
  } catch { /* el navegador no permite notificaciones */ }
}
const pedirPermisoNotificar = () => {
  try { if ("Notification" in window && Notification.permission === "default") Notification.requestPermission(); } catch { /* nada */ }
};
function zonaFlotantes() {
  let z = $("#vivoFlotantes");
  if (!z) { z = document.createElement("div"); z.id = "vivoFlotantes"; z.className = "vivo-flotantes"; document.body.appendChild(z); }
  return z;
}

function panelVivo(conLote = false) {
  const f = document.createElement("div");
  f.className = "fondo";
  f.innerHTML = `<div class="card modal vivo" role="dialog" aria-live="polite">
    <div class="fila"><div><h2>Calificando con IA <span class="vivo-luz" data-v="luz"></span></h2>
      <div class="muted" style="font-size:13px" data-v="sub">Preparando…</div></div>
      <span class="esp"></span><span class="chip ia" data-v="modo"></span></div>
    <div class="vivo-modelo" data-v="modelo" hidden></div>
    ${conLote ? '<div class="vivo-lote" data-v="lote"></div><ol class="vivo-hechos" data-v="hechos"></ol>' : ""}
    <div class="vivo-barra"><div data-v="barra"></div></div>
    <div class="fila muted" style="font-size:13px"><span data-v="estado">Iniciando…</span><span class="esp"></span><span data-v="reloj">0:00</span></div>
    <ol class="vivo-pasos" data-v="pasos"></ol>
    <div data-v="crit"></div>
    <div class="fila"><span data-v="final"></span><span class="esp"></span><span data-v="acciones"></span>
      <button class="btn" data-v="cancelar">Cancelar</button><button class="btn" data-v="cerrar">Seguir en segundo plano</button></div></div>`;
  document.body.appendChild(f);
  const q = (k) => f.querySelector(`[data-v="${k}"]`);
  let pasos = new Map(), inicio = Date.now();
  const reloj = setInterval(() => {
    const s = Math.round((Date.now() - inicio) / 1000);
    q("reloj").textContent = mmss(s);
  }, 1000);
  const pintar = () => {
    const lista = [...pasos.values()].sort((a, b) => (a.id === "final") - (b.id === "final"));   // la decisión final, al último
    q("pasos").innerHTML = lista.map((p) => `<li class="${p.estado}"><span class="punto"></span><div>
        <div>${esc(p.texto)}${p.cache && p.estado === "listo" ? ' <small class="muted">(ya analizado antes, sin costo)</small>' : ""}</div>
        ${p.detalle ? `<div class="det">${esc(p.detalle)}</div>` : ""}</div></li>`).join("");
    const listos = lista.filter((p) => p.estado === "listo").length;
    q("barra").style.width = `${lista.length ? Math.round((listos / lista.length) * 100) : 0}%`;
    const ahora = lista.filter((p) => p.estado === "en_curso").map((p) => p.texto);
    q("estado").textContent = ahora.length ? `Ahora: ${ahora.join(" · ")}` : `${listos} de ${lista.length} pasos listos`;
    const ul = q("pasos").querySelector("li.en_curso");
    if (ul) ul.scrollIntoView({ block: "nearest" });
  };
  let boton = null, terminado = false;
  const etiquetaBoton = () => {
    if (!boton) return;
    const quien = panel.estudiante ? ` · ${panel.estudiante}` : "";
    boton.className = `vivo-flotante ${terminado ? (panel.error ? "mal" : "ok") : ""}`;
    boton.innerHTML = terminado ? `${panel.error ? "No se pudo calificar" : "Calificado con IA"}${esc(quien)} · <b>Ver</b>`
      : `<span class="vivo-luz"></span>Calificando${esc(quien)} · <b>Ver progreso</b>`;
  };
  const panel = {
    abierto: true,
    ocultar() {                      // sigue calificando sin la ventana; un botón flotante la vuelve a abrir
      panel.abierto = false;
      f.hidden = true;
      pedirPermisoNotificar();
      if (!boton) {
        boton = document.createElement("button");
        boton.type = "button";
        boton.onclick = () => panel.mostrar();
        zonaFlotantes().appendChild(boton);
      }
      boton.hidden = false;
      etiquetaBoton();
    },
    mostrar() { f.hidden = false; panel.abierto = true; if (boton) boton.hidden = true; },
    nuevo(i, total) {
      pasos = new Map(); inicio = Date.now(); q("crit").innerHTML = ""; q("final").innerHTML = "";
      if (q("lote")) q("lote").textContent = `Trabajo ${i} de ${total}`;
      pintar();
    },
    evento(ev) {
      if (!f.isConnected) return;
      if (ev.tipo === "inicio") {
        q("sub").textContent = `${ev.estudiante} · ${ev.archivo}`;
        panel.estudiante = ev.estudiante;
        etiquetaBoton();
        panel.base = `${TIP[ev.modo]} · exigencia ${exigencia(ev.exigencia)[3]}`;
        q("modo").textContent = `${panel.base} · ${ev.modelo}`;
      } else if (ev.tipo === "modelo") {
        q("modo").textContent = `${panel.base || ""} · ${ev.modelo}`;
        const m = q("modelo");
        m.hidden = false;
        m.innerHTML = `Analizando con <b>${esc(ev.modelo)}</b>${ev.motivo ? ` <span class="muted">· cambió porque ${esc(ev.motivo)}</span>` : ""}`;
      } else if (ev.tipo === "paso") {
        pasos.set(ev.id, { ...(pasos.get(ev.id) || {}), ...ev });
        pintar();
      } else if (ev.tipo === "criterios") {
        q("crit").innerHTML = `<h3 class="vivo-h">Cómo lo calificó</h3><table class="vivo-crit">${ev.lista.map((c) => `<tr>
            <td><b>${esc(c.criterio)}</b><div class="det">${esc(c.justificacion)}</div></td>
            <td><span class="chip ${c.pts >= c.max ? "ok" : c.pts > 0 ? "ia" : "mal"}">${esc(c.nivel)}</span></td>
            <td class="nota">${num(c.pts)}<small>/${num(c.max)}</small></td></tr>`).join("")}</table>`;
      }
    },
    registrar(nombre, nota, error) {
      q("hechos")?.insertAdjacentHTML("beforeend", `<li class="${error ? "error" : "listo"}"><span class="punto"></span>
        <span>${esc(nombre)}</span><span class="esp"></span><b>${error ? "error" : `${num(nota)} / 20`}</b></li>`);
    },
    terminado(res, enlace, mensaje) {
      clearInterval(reloj);
      terminado = true;
      q("cancelar").hidden = true;
      etiquetaBoton();
      if (!panel.abierto) notificar("Calificado con IA", `${res?.estudiante || panel.estudiante || "El trabajo"}${res?.calificacion ? ` · nota propuesta ${num(res.calificacion.nota)} / 20` : ""}`);
      q("luz").classList.add("apagada");
      if (res) q("final").innerHTML = `Nota propuesta: <b class="vivo-nota">${num(res.calificacion?.nota)}</b> / 20 ${chipIA(res.deteccion?.pct_ia, res.deteccion?.nivel)}`;
      if (mensaje) q("estado").textContent = mensaje;
      else q("estado").textContent = `Terminado${res?.analisis ? ` · ${res.analisis}` : ""}`;
      q("barra").style.width = "100%";
      if (enlace) { q("acciones").innerHTML = `<a class="btn prim" href="${enlace}">Revisar y confirmar</a>`; q("acciones").onclick = () => panel.cerrar(); }
      q("cerrar").textContent = "Cerrar";
    },
    fallo(msg) {
      clearInterval(reloj);
      terminado = true;
      q("cancelar").hidden = true;
      panel.error = true;
      etiquetaBoton();
      if (!panel.abierto) notificar("No se pudo calificar con IA", `${panel.estudiante || ""} ${msg}`.trim(), true);
      q("luz").classList.add("apagada");
      q("estado").textContent = "No se pudo terminar";
      q("final").innerHTML = `<span class="chip mal">${esc(msg)}</span>`;
      q("cerrar").textContent = "Cerrar";
    },
    cerrar() { clearInterval(reloj); panel.abierto = false; f.remove(); boton?.remove(); },
  };
  q("cancelar").onclick = async () => {        // corta la calificación en el servidor (lo analizado queda guardado)
    if (!panel.eid) return;
    q("cancelar").disabled = true;
    q("estado").textContent = "Cancelando…";
    try { await api(`/entregas/${panel.eid}/calificar-ia/cancelar`, { method: "POST" }); } catch (e) { aviso(e.message, true); }
  };
  q("cerrar").onclick = () => (terminado ? panel.cerrar() : panel.ocultar());
  return panel;
}

async function vistaNotas() {
  const t = S.tarea, r = t.rubrica;
  if (r?.estado !== "PUBLICADA") {
    shell(`${cabTarea("notas")}<div class="card vacio">Primero publica la rúbrica de esta tarea.<br><br>
      <a class="btn prim" href="#/tarea/${t.id}/rubrica">Ir a la rúbrica</a></div>`);
    return enlazarCabTarea();
  }
  S.entregas = await api(`/tareas/${t.id}/entregas`);
  const conf = S.entregas.filter((e) => e.estado === "CONFIRMADA");
  const notas = S.entregas.filter((e) => e.nota !== null).map((e) => Number(e.nota));
  const prom = notas.length ? notas.reduce((a, b) => a + b, 0) / notas.length : null;
  const filas = S.entregas.map((e) => `<tr data-fila="${e.id}">
      <td><button class="nombre-edit" data-nombre="${e.id}" title="Editar nombre y código">${esc(e.estudiante)}</button>
        ${e.codigo ? `<div class="muted" style="font-size:12px;padding-left:4px">${esc(e.codigo)}</div>` : ""}</td>
      <td class="muted" style="font-size:13px">${esc(e.archivo_nombre)}</td>
      <td class="nota">${e.nota === null ? '<span class="muted">—</span>' : num(e.nota)}</td>
      <td><div class="acc"><a class="btn chico" href="#/tarea/${t.id}/notas/${e.id}">Revisar</a>
        <button class="btn-ico peligro" data-borrar="${e.id}" title="Eliminar trabajo" aria-label="Eliminar trabajo">${ic("basura")}</button></div></td></tr>`).join("");
  shell(`${cabTarea("notas")}
    <label class="drop" id="drop" style="margin-bottom:16px"><b>Sube los trabajos (PDF o Word)</b><br>Puedes elegir varios. El nombre del archivo será el del estudiante.<input type="file" id="trabajos" accept=".pdf,.docx" multiple hidden></label>
    <div class="barra">
      <span class="esp"></span>
      <span class="muted">Promedio <b>${prom === null ? "—" : num(prom)}</b> · Confirmadas <b>${conf.length}/${S.entregas.length}</b></span></div>
    <table class="tabla"><thead><tr><th>Estudiante</th><th>Archivo</th><th>Nota /20</th><th></th></tr></thead>
      <tbody>${filas || '<tr><td colspan="4" class="vacio">Aún no hay trabajos. Súbelos arriba.</td></tr>'}</tbody></table>`);
  enlazarCabTarea();
  const subir = async (files) => {
    if (!files?.length) return;
    const fd = new FormData();
    [...files].forEach((f) => fd.append("archivos", f));
    try { const r = await api(`/tareas/${t.id}/entregas`, { method: "POST", body: fd }); aviso(`${r.creadas.length} trabajo(s) subido(s).`); vistaNotas(); }
    catch (e) { aviso(e.message, true); }
  };
  $("#trabajos").onchange = (e) => subir(e.target.files);
  const drop = $("#drop");
  drop.ondragover = (e) => { e.preventDefault(); drop.classList.add("sobre"); };
  drop.ondragleave = () => drop.classList.remove("sobre");
  drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove("sobre"); subir(e.dataTransfer.files); };
  document.querySelectorAll("[data-ia]").forEach((b) => b.onclick = async () => {
    document.querySelectorAll(`[data-ia="${b.dataset.ia}"]`).forEach((x) => (x.disabled = true));
    const panel = panelVivo();
    try {
      const r = await calificarEnVivo(b.dataset.ia, b.dataset.modo, panel);
      panel.terminado(r, `#/tarea/${t.id}/notas/${b.dataset.ia}`);
    } catch (e) { panel.fallo(e.message); }
    if (location.hash.endsWith("/notas")) vistaNotas();
  });
  document.querySelectorAll("[data-borrar]").forEach((b) => b.onclick = () => {
    const e = S.entregas.find((x) => x.id === Number(b.dataset.borrar));
    confirmar(`¿Eliminar el trabajo de ${e.estudiante}?`, async () => { await api(`/entregas/${e.id}`, { method: "DELETE" }); vistaNotas(); });
  });
  document.querySelectorAll("[data-nombre]").forEach((b) => b.onclick = () => editarNombre(S.entregas.find((x) => x.id === Number(b.dataset.nombre))));
}

function editarNombre(e) {
  const f = modal(`<h2>Datos del estudiante</h2>
    <label class="campo">Nombre<input type="text" id="eNom" value="${esc(e.estudiante)}"></label>
    <label class="campo">Código (opcional)<input type="text" id="eCod" value="${esc(e.codigo || "")}"></label>
    <div class="fila" style="justify-content:flex-end"><button class="btn" data-cerrar>Cancelar</button><button class="btn prim" id="ok">Guardar</button></div>`);
  f.querySelector("#ok").onclick = async () => {
    try { await api(`/entregas/${e.id}`, { method: "PATCH", body: { estudiante: $("#eNom").value, codigo: $("#eCod").value || null } }); f.remove(); vistaNotas(); }
    catch (err) { aviso(err.message, true); }
  };
}

// ---- Revisión de un trabajo
async function vistaRevision(eid) {
  const t = S.tarea;
  if (!S.entregas.length || !S.entregas.some((e) => e.id === eid)) S.entregas = await api(`/tareas/${t.id}/entregas`);
  S.rev = await api(`/entregas/${eid}/calificacion`);
  pintarRevision();
}

// Word del estudiante con docx-preview (static/vendor): se dibuja una vez por trabajo y se reutiliza
const _scripts = {};
function cargarScript(src) {
  return (_scripts[src] ||= new Promise((ok, mal) => {
    const s = document.createElement("script");
    s.src = src; s.onload = ok; s.onerror = () => { delete _scripts[src]; mal(new Error(`No se pudo cargar ${src}`)); };
    document.head.appendChild(s);
  }));
}

function ajustarWord(caja) {   // la página entera a lo ancho del panel (sin barra horizontal)
  const w = caja.querySelector(".docx-wrapper"), pag = caja.querySelector("section.docx");
  if (!w || !pag) return;
  w.style.zoom = "";
  w.style.zoom = String(S.wordZoom ?? Math.min(1, (caja.clientWidth - 4) / (pag.offsetWidth + 32)));
}

async function mostrarWord(e) {
  const lugar = $("#visorWord");
  if (!lugar) return;
  if (S.wordVista?.id === e.id) {               // ya dibujado: se reutiliza y vuelve a la misma posición
    lugar.replaceWith(S.wordVista.caja); ajustarWord(S.wordVista.caja); S.wordVista.caja.scrollTop = S.wordVista.scroll || 0;
    if (S.wordVista.caja.classList.contains("como-pdf")) document.querySelectorAll("[data-zoom]").forEach((b) => (b.hidden = true));
    return;
  }
  const caja = document.createElement("div");
  caja.className = "visor-word";
  caja.innerHTML = '<div class="cargando" style="padding:18px">Abriendo el documento…</div>';
  lugar.replaceWith(caja);
  S.wordVista = { id: e.id, caja };
  try {   // tal cual lo armó Word: PDF hecho por el propio Word (se convierte una sola vez y queda guardado)
    const r = await fetch(archivoUrl(`/entregas/${e.id}/vista.pdf`));
    if (r.ok) {
      const url = URL.createObjectURL(await r.blob());
      caja.innerHTML = `<iframe class="visor" style="height:680px;width:100%;border:0" src="${url}#view=FitH" title="Trabajo"></iframe>`;
      caja.classList.add("como-pdf");
      document.querySelectorAll("[data-zoom]").forEach((b) => (b.hidden = true));
      return;
    }
  } catch { /* sin Word en el servidor: se usa el visor del navegador */ }
  try {
    await cargarScript("vendor/jszip.min.js");
    await cargarScript("vendor/docx-preview.min.js");
    const r = await fetch(archivoUrl(`/entregas/${e.id}/archivo`));
    if (!r.ok) throw new Error("no se pudo descargar el archivo");
    const blob = await r.blob();
    caja.innerHTML = "";
    await window.docx.renderAsync(blob, caja, null, { className: "docx", inWrapper: true, breakPages: true, ignoreLastRenderedPageBreak: false,
      renderHeaders: true, renderFooters: true, renderFootnotes: true, renderEndnotes: true, experimental: true, useBase64URL: true });
    ajustarWord(caja);
  } catch (err) {
    caja.innerHTML = `<div class="texto">${esc(e.texto) || "(el documento no tiene texto legible)"}</div>`;
    aviso(`No se pudo mostrar el Word con su formato (${err.message}); se muestra el texto.`, true);
  }
}
window.addEventListener("resize", () => { if (S.wordVista?.caja?.isConnected) ajustarWord(S.wordVista.caja); });

// Imágenes «delante/detrás del texto» de Word (logos del encabezado): docx-preview las ubica respecto del párrafo donde
// están ancladas y quedan encima del texto; Word las ubica respecto del margen de la página. Se recolocan así.
function fijarFlotantes(caja) {
  caja.querySelectorAll("section.docx div").forEach((d) => {
    if (d.style.width !== "0px" || d.style.height !== "0px" || !d.querySelector("img")) return;
    const pag = d.closest("section.docx");
    const cs = getComputedStyle(pag);
    if (cs.position === "static") pag.style.position = "relative";
    const izq = d.style.left || "0px", arr = d.style.top || "0px";
    d.style.position = "absolute";
    d.style.left = `calc(${cs.paddingLeft} + ${izq})`;
    d.style.top = `calc(${cs.paddingTop} + ${arr})`;
    d.style.zIndex = "1";
  });
}

function pintarRevision() {
  if (S.wordVista?.caja?.isConnected) S.wordVista.scroll = S.wordVista.caja.scrollTop;
  const t = S.tarea, r = t.rubrica, e = S.rev, ca = e.calificacion;
  const conf = ca?.estado === "CONFIRMADA";
  const det = Object.fromEntries(e.detalles.map((d) => [d.criterio_id, d]));
  const sel = Object.fromEntries(e.detalles.map((d) => [d.criterio_id, d.nivel_id]));
  const i = S.entregas.findIndex((x) => x.id === e.id);
  const prev = S.entregas[i - 1], next = S.entregas[i + 1];
  const pdf = e.archivo_nombre.toLowerCase().endsWith(".pdf");
  const fila = (c) => det[c.id]?.justificacion ? `<tr class="just"><td colspan="${c.niveles.length + 1}">
      <span class="chip ${det[c.id].fuente === "IA" ? "ia" : ""}">${det[c.id].fuente === "IA" ? "IA" : "Docente"}</span> ${esc(det[c.id].justificacion)}</td></tr>` : "";
  const faltan = r.criterios.length - e.detalles.length;
  shell(`${cabTarea("notas")}
    <div class="barra"><a class="btn" href="#/tarea/${t.id}/notas">← Todos los trabajos</a>
      <button class="btn-ico peligro" id="borrarTrabajo" title="Eliminar trabajo" aria-label="Eliminar trabajo">${ic("basura")}</button><span class="esp"></span>
      <a class="btn" ${prev ? `href="#/tarea/${t.id}/notas/${prev.id}"` : "disabled"}>‹ Anterior</a>
      <span class="muted">${i + 1} de ${S.entregas.length}</span>
      <a class="btn" ${next ? `href="#/tarea/${t.id}/notas/${next.id}"` : "disabled"}>Siguiente ›</a></div>
    <div class="revision">
      <section class="doc">${pdf ? `<iframe class="visor" style="height:680px" src="${archivoUrl(`/entregas/${e.id}/archivo`)}#view=FitH" title="Trabajo"></iframe>`
        : `<div class="doc-barra"><span class="esp"></span>
            <button class="btn chico" data-zoom="-" title="Alejar">−</button><button class="btn chico" data-zoom="fit" title="Ajustar al ancho">Ajustar</button><button class="btn chico" data-zoom="+" title="Acercar">+</button>
            <a class="btn chico" href="${archivoUrl(`/entregas/${e.id}/archivo`)}" title="Descargar el Word original">Word</a></div>
          <div id="visorWord"></div>`}</section>
      <section class="card" style="display:grid;gap:14px">
        <div class="fila"><div><h2 style="font-size:20px">${esc(e.estudiante)}</h2><div class="muted" style="font-size:13px">${esc(e.archivo_nombre)}</div></div>
          <span class="esp"></span><div class="notagrande">${ca?.nota === null || !ca ? "—" : num(ca.nota)} <small>/ 20</small></div></div>
        <div class="fila"><span class="esp"></span>${conf ? '<button class="btn" id="reabrir">Reabrir para editar</button>'
            : selectorExigencia() + btnCalificar('data-cal="imagenes"', "btn prim")}</div>
        ${gridLectura(r, { sel, clic: !conf, fila })}
        <label class="campo">Retroalimentación para el estudiante<textarea id="coment" rows="3" ${conf ? "disabled" : ""}>${esc(ca?.comentario || "")}</textarea></label>
        ${conf ? "" : `<div class="fila"><span class="muted">${faltan > 0 ? `Faltan ${faltan} criterio(s)` : "Todos los criterios valorados"}</span><span class="esp"></span>
          <button class="btn" id="guardarCal">Guardar</button><button class="btn ok" id="confirmar" ${faltan > 0 ? "disabled" : ""}>Confirmar nota</button></div>`}
        ${bloqueAutoria(e.deteccion)}
      </section></div>`);
  enlazarCabTarea();
  if (!pdf) {
    document.querySelectorAll("[data-zoom]").forEach((b) => b.onclick = () => {
      const caja = S.wordVista?.caja, w = caja?.querySelector(".docx-wrapper");
      if (!w) return;
      const actual = Number(w.style.zoom) || 1;
      S.wordZoom = b.dataset.zoom === "fit" ? null : Math.min(2, Math.max(0.3, actual + (b.dataset.zoom === "+" ? 0.15 : -0.15)));
      ajustarWord(caja);
    });
    mostrarWord(e);
  }
  const accion = async (ruta, body, msg) => {
    try { S.rev = await api(ruta, body ? { method: "PUT", body } : { method: "POST" }); if (msg) aviso(msg); pintarRevision(); }
    catch (err) { aviso(err.message, true); }
  };
  document.querySelectorAll("td[data-nv]").forEach((td) => td.onclick = () => {
    const cr = Number(td.dataset.cr);   // clic sobre el nivel ya elegido = deseleccionarlo
    const cambio = td.classList.contains("sel") ? { quitar: [cr] } : { detalles: [{ criterio_id: cr, nivel_id: Number(td.dataset.nv) }] };
    accion(`/entregas/${e.id}/calificacion`, { ...cambio, comentario: $("#coment").value });
  });
  enlazarExigencia();
  document.querySelectorAll("[data-cal]").forEach((b) => b.onclick = () => (ca
    ? confirmar("¿Estás seguro que quieres volver a calificar con IA?", () => calificarAqui(b), "Volver a calificar")
    : calificarAqui(b)));
  const calificarAqui = async (b) => {
    const modo = b.dataset.cal;
    document.querySelectorAll("[data-cal]").forEach((x) => (x.disabled = true));
    const panel = panelVivo(), ruta = location.hash;
    try {
      const r = await calificarEnVivo(e.id, modo, panel);
      panel.terminado(r, ruta);
      if (location.hash === ruta) { S.rev = r; pintarRevision(); }   // si el docente se fue a otra pantalla, no se la cambia
    } catch (err) { panel.fallo(err.message); if (location.hash === ruta) pintarRevision(); }
  };
  $("#reabrir") && ($("#reabrir").onclick = () => accion(`/entregas/${e.id}/reabrir`));
  $("#borrarTrabajo").onclick = () => confirmar(`¿Eliminar el trabajo de ${e.estudiante}? Se borran el archivo y su calificación.`, async () => {
    await api(`/entregas/${e.id}`, { method: "DELETE" });
    aviso("Trabajo eliminado.");
    location.hash = `#/tarea/${t.id}/notas`;
  });
  $("#guardarCal") && ($("#guardarCal").onclick = () => accion(`/entregas/${e.id}/calificacion`, { comentario: $("#coment").value }, "Guardado."));
  $("#confirmar") && ($("#confirmar").onclick = () => accion(`/entregas/${e.id}/calificacion`, { comentario: $("#coment").value, confirmar: true }, "Nota confirmada."));
}

// ---- Registro de notas del curso (mismo promedio ponderado que el Excel)
let regTmp = -1;
const CHIP_SIN_GUARDAR = '<span class="chip warn">Cambios sin guardar</span>';
const chipCond = (cond) => (cond ? `<span class="chip ${cond === "Aprobado" ? "ok" : "mal"}">${cond}</span>` : "");
const regNum = (x) => (x === null || x === undefined || x === "" ? null : Number(String(x).replace(",", ".")));
const reg2 = (x) => (x === null ? "" : String(Math.round(x * 100) / 100));

function regValor(e, a) {
  if (e.tarea_id) { const x = S.reg.notas_tarea[`${e.tarea_id}_${a.id}`]; if (x && x.confirmada) return x.nota; }   // si no, la nota a mano
  const v = regNum(S.reg.notas[`${e.id}_${a.id}`]);
  return v === null || Number.isNaN(v) || v < 0 || v > 20 ? null : v;
}
function regFila(a) {
  const { vacias_cero: cero, redondear, nota_minima } = S.reg.config;
  const proms = S.reg.componentes.map((co) => {
    let num = 0, den = 0, n = 0;
    for (const e of co.evaluaciones) {
      const v = regValor(e, a), p = Number(e.peso) || 0;
      if (v !== null) { num += v * p; den += p; n++; } else if (cero) den += p;
    }
    if (!co.evaluaciones.length) return null;
    if (!n) return cero ? 0 : null;
    return den ? num / den : null;
  });
  let num = 0, den = 0;
  S.reg.componentes.forEach((co, i) => { const p = Number(co.peso) / 100; if (proms[i] !== null) { num += proms[i] * p; den += p; } else if (cero) den += p; });
  const pp = proms.some((x) => x !== null) && den ? num / den : null;
  const fin = pp === null ? null : redondear ? Math.round(pp + 1e-9) : Math.round(pp * 100) / 100;
  return { proms, pp, fin, cond: fin === null ? "" : fin >= Number(nota_minima) ? "Aprobado" : "Desaprobado" };
}
function regSucio() {
  S.regSucio = true;
  const c = $("#regEstado");
  if (c) c.innerHTML = CHIP_SIN_GUARDAR;
}

async function vistaRegistro(id) {
  S.curso = S.cursos.find((c) => c.id === id) || null;
  if (!S.reg || S.reg.curso.id !== id || !S.regSucio) { S.reg = await api(`/cursos/${id}/registro`); S.regSucio = false; S.regEstrAbierta = undefined; }
  S.regPintar = pintarRegistro;
  pintarRegistro();
}

function plantillaRegistro() {
  const tareas = S.reg.tareas;
  const ev = (nombre, extra = {}) => ({ id: regTmp--, nombre, peso: 1, tarea_id: null, ...extra });
  S.reg.componentes = [
    { id: regTmp--, nombre: "Prácticas", peso: 20, evaluaciones: tareas.length ? tareas.map((t) => ev(t.titulo.slice(0, 80), { tarea_id: t.id, tarea: t.titulo }))
      : [ev("Práctica 1"), ev("Práctica 2"), ev("Práctica 3")] },
    { id: regTmp--, nombre: "Examen", peso: 40, evaluaciones: [ev("Examen parcial"), ev("Examen final")] },
    { id: regTmp--, nombre: "Cuestionarios", peso: 10, evaluaciones: [ev("Cuestionario 1"), ev("Cuestionario 2")] },
    { id: regTmp--, nombre: "Participaciones", peso: 30, evaluaciones: [ev("Participación")] },
  ];
  regSucio(); pintarRegistro();
}

function pintarRegistro() {
  const abierto = $("#regEstr");
  if (abierto) S.regEstrAbierta = abierto.open;          // al volver a pintar, el panel queda como estaba
  const act = document.activeElement, ds = act?.dataset || {};
  const foco = ["k", "a", "c", "ev", "cc"].filter((k) => ds[k] !== undefined).map((k) => `[data-${k}="${ds[k]}"]`).join("")
    || (act?.id && act.closest?.("#app") ? `#${act.id}` : "");
  const R = S.reg, cfg = R.config, comps = R.componentes, cu = R.curso;
  const suma = comps.reduce((s, c) => s + (Number(c.peso) || 0), 0), sumaOk = Math.abs(suma - 100) < 0.01;
  const usadas = new Set(comps.flatMap((c) => c.evaluaciones.map((e) => e.tarea_id)).filter(Boolean));
  const pendientes = Object.entries(R.notas_tarea).filter(([k, x]) => !x.confirmada && usadas.has(Number(k.split("_")[0]))).length;
  const optTareas = (e) => `<option value="">Nota escrita a mano</option>` + R.tareas.map((t) =>
    `<option value="${t.id}" ${e.tarea_id === t.id ? "selected" : ""} ${usadas.has(t.id) && e.tarea_id !== t.id ? "disabled" : ""}>Tarea: ${esc(t.titulo)}</option>`).join("");
  const estructura = comps.length ? comps.map((co, i) => `<div class="reg-comp">
      <div class="sil-fila"><input type="text" data-c="${i}.nombre" value="${esc(co.nombre)}" placeholder="Componente (Prácticas, Examen…)">
        <label class="reg-peso"><input type="number" data-c="${i}.peso" value="${co.peso}" min="0" max="100" step="1"> %</label>
        <button class="btn chico peligro" data-quitarcomp="${i}">Quitar</button></div>
      ${co.evaluaciones.map((e, j) => `<div class="sil-fila reg-ev"><span class="sil-n">${j + 1}.</span>
        <input type="text" data-ev="${i}.${j}.nombre" value="${esc(e.nombre)}" placeholder="Nombre de la evaluación">
        <label class="reg-peso" data-tip="Peso dentro de «${esc(co.nombre)}» (1 = igual que las demás)">× <input type="number" data-ev="${i}.${j}.peso" value="${e.peso}" min="0.1" step="0.5"></label>
        <select data-ev="${i}.${j}.tarea_id">${optTareas(e)}</select>
        <button class="btn chico peligro" data-quitarev="${i}.${j}">Quitar</button></div>`).join("")}
      <div class="fila"><button class="btn chico" data-addev="${i}">${ic("mas")}Evaluación</button>
        ${R.tareas.some((t) => !usadas.has(t.id)) ? `<button class="btn chico" data-addtareas="${i}" data-tip="Una evaluación por cada tarea del curso que aún no está en el registro">${ic("mas")}Tareas del curso</button>` : ""}</div></div>`).join("")
    : `<div class="vacio" style="padding:18px">Aún no hay componentes. <button class="btn prim" id="plantilla">Usar plantilla típica</button>
       <div class="muted" style="font-size:13px;margin-top:8px">Prácticas 20 % (las tareas del curso) · Examen 40 % (parcial y final) · Cuestionarios 10 % · Participaciones 30 %</div></div>`;

  const filas = R.alumnos.map((a, r) => {
    const f = regFila(a);
    let c = 2;
    const celdas = comps.map((co, i) => co.evaluaciones.map((e) => {
      const cc = c++;
      const x = e.tarea_id ? R.notas_tarea[`${e.tarea_id}_${a.id}`] : null;
      if (x) return `<td class="reg-n"><span class="reg-tarea ${x.confirmada ? "" : "pend"}" title="${x.confirmada ? "De la tarea (confirmada)" : "Propuesta sin confirmar: no cuenta hasta confirmarla"}">${num(x.nota)}</span></td>`;
      const v = R.notas[`${e.id}_${a.id}`] ?? "";
      return `<td class="reg-n"><input class="nota${e.tarea_id ? " a-mano" : ""}" data-r="${r}" data-cc="${cc}" data-k="${e.id}_${a.id}" value="${esc(v)}" inputmode="decimal"
        ${e.tarea_id ? 'title="Sin trabajo calificado en esta tarea: puedes escribir la nota a mano"' : ""}></td>`;
    }).join("") + `<td class="reg-p" data-p="${i}_${a.id}">${reg2(f.proms[i])}</td>`).join("");
    return `<tr><td class="reg-fijo c0">${r + 1}</td>
      <td class="reg-fijo c1"><input data-r="${r}" data-cc="0" data-a="${r}.codigo" value="${esc(a.codigo || "")}" placeholder="Código"></td>
      <td class="reg-fijo c2"><input data-r="${r}" data-cc="1" data-a="${r}.nombres" value="${esc(a.nombres)}" placeholder="Apellidos y nombres"></td>
      ${celdas}<td class="reg-f" data-pp="${a.id}">${reg2(f.pp)}</td><td class="reg-f fin" data-fin="${a.id}">${f.fin === null ? "" : f.fin}</td>
      <td data-cond="${a.id}">${chipCond(f.cond)}</td>
      <td>${a.trabajos ? `<span class="muted" title="Tiene trabajos subidos: no se puede quitar">${a.trabajos} trab.</span>` : `<button class="btn chico peligro" data-quitaralu="${r}" title="Quitar alumno">×</button>`}</td></tr>`;
  }).join("");
  const cab1 = comps.map((co) => `<th colspan="${co.evaluaciones.length + 1}" class="reg-g">${esc(co.nombre)} <span>(${num(co.peso)} %)</span></th>`).join("");
  const cab2 = comps.map((co) => co.evaluaciones.map((e) => `<th title="${e.tarea_id ? `Tarea: ${esc(e.tarea || "")}` : "Nota escrita a mano"}">${esc(e.nombre)}
      ${Number(e.peso) !== 1 ? `<small>×${num(e.peso)}</small>` : ""}${e.tarea_id ? "<small>tarea</small>" : ""}</th>`).join("") + '<th class="reg-p">Prom.</th>').join("");

  shell(`<div class="cab"><div><div class="migas"><a href="#/curso/${cu.id}">${esc(cu.nombre)}</a> › Registro de notas</div><h1>Registro de notas</h1>
      <div class="fila" id="regEstado">${S.regSucio ? CHIP_SIN_GUARDAR : '<span class="chip">Guardado</span>'}</div></div>
      <div class="fila"><a class="btn" id="regExcel" href="#/curso/${cu.id}/descargar" data-tip="Listado final y Excel del curso">Descargar notas</a>
        <button class="btn prim" id="regGuardar">Guardar</button></div></div>
    <details class="card reg-estr" id="regEstr" ${S.regEstrAbierta ?? (!comps.length || !sumaOk) ? "open" : ""}><summary><b>Estructura de evaluación</b>
        <span class="chip ${sumaOk ? "ok" : "mal"}">${comps.length} componente(s) · suman ${num(suma)} %</span></summary>
      <div class="reg-comps">${estructura}</div>
      ${comps.length ? `<button class="btn chico" id="addComp">${ic("mas")}Componente</button>` : ""}
      <div class="fila reg-cfg">
        <label class="campo" style="width:170px">Nota mínima aprobatoria<input type="number" id="cfgMin" value="${cfg.nota_minima}" min="0" max="20" step="0.5"></label>
        <label class="reg-check"><input type="checkbox" id="cfgCero" ${cfg.vacias_cero ? "checked" : ""}> Notas vacías cuentan como 0
          <small>Desmarcado: promedio con lo ya evaluado (avance). Márcalo al cierre del semestre.</small></label>
        <label class="reg-check"><input type="checkbox" id="cfgRed" ${cfg.redondear ? "checked" : ""}> Redondear la nota final <small>10,5 → 11</small></label></div></details>
    ${pendientes ? `<p class="aviso-bib" style="margin:12px 0 0">${pendientes} nota(s) de tareas están sin confirmar y no cuentan todavía. Confírmalas en «Calificar trabajos» de cada tarea.</p>` : ""}
    <div class="barra" style="margin-top:16px"><button class="btn" id="addAlu">${ic("mas")}Alumno</button><button class="btn" id="pegarAlu" data-tip="También puedes pegar desde Excel en cualquier celda">${ic("portapapeles")}Pegar lista</button></div>
    ${comps.length ? `<div class="reg-tabla"><table class="reg"><thead><tr><th rowspan="2" class="reg-fijo c0">N°</th><th rowspan="2" class="reg-fijo c1">Código</th>
        <th rowspan="2" class="reg-fijo c2">Apellidos y nombres</th>${cab1}<th rowspan="2">Promedio ponderado</th><th rowspan="2">Nota final</th><th rowspan="2">Condición</th><th rowspan="2"></th></tr>
        <tr>${cab2}</tr></thead>
      <tbody id="regCuerpo">${filas || `<tr><td colspan="99" class="vacio">Aún no hay alumnos. Se agregan solos al subir trabajos en las tareas, o usa «+ Alumno» / «Pegar lista de alumnos».</td></tr>`}</tbody>
      <tfoot id="regPie"></tfoot></table></div>` : ""}`);
  pintarPieRegistro();
  enlazarRegistro();
  if (foco) document.querySelector(foco)?.focus();
}

function pintarPieRegistro() {
  const pie = $("#regPie");
  if (!pie) return;
  const R = S.reg, filas = R.alumnos.map(regFila);
  const stats = (vals) => { const v = vals.filter((x) => x !== null); return v.length ? [v.reduce((s, x) => s + x, 0) / v.length, Math.max(...v), Math.min(...v)] : [null, null, null]; };
  const cols = [];
  R.componentes.forEach((co, i) => { co.evaluaciones.forEach((e) => cols.push(stats(R.alumnos.map((a) => regValor(e, a))))); cols.push(stats(filas.map((f) => f.proms[i]))); });
  cols.push(stats(filas.map((f) => f.pp)), stats(filas.map((f) => f.fin)));
  const apr = filas.filter((f) => f.cond === "Aprobado").length, des = filas.filter((f) => f.cond === "Desaprobado").length;
  pie.innerHTML = ["Promedio del aula", "Nota más alta", "Nota más baja"].map((t, k) => `<tr><td class="reg-fijo c0"></td><td class="reg-fijo c1"></td><td class="reg-fijo c2"><b>${t}</b></td>
      ${cols.map((s) => `<td>${reg2(s[k])}</td>`).join("")}<td>${k === 0 ? `<span class="chip ok">${apr} aprob.</span>` : k === 1 ? `<span class="chip mal">${des} desaprob.</span>` : ""}</td><td></td></tr>`).join("");
}

function recalcularFila(a) {
  const f = regFila(a);
  f.proms.forEach((p, i) => { const td = document.querySelector(`[data-p="${i}_${a.id}"]`); if (td) td.textContent = reg2(p); });
  document.querySelector(`[data-pp="${a.id}"]`).textContent = reg2(f.pp);
  document.querySelector(`[data-fin="${a.id}"]`).textContent = f.fin === null ? "" : f.fin;
  document.querySelector(`[data-cond="${a.id}"]`).innerHTML = chipCond(f.cond);
  pintarPieRegistro();
}

function nuevoAlumno(codigo = "", nombres = "") {
  const a = { id: regTmp--, codigo, nombres, trabajos: 0 };
  S.reg.alumnos.push(a);
  return a;
}

function enlazarRegistro() {
  const R = S.reg;
  const repintar = () => setTimeout(pintarRegistro, 0);   // deja terminar el clic/blur antes de redibujar
  $("#regEstr").ontoggle = (e) => { S.regEstrAbierta = e.target.open; };   // queda como el docente lo dejó
  // estructura: se aplica al salir del campo (y se vuelve a pintar la tabla)
  document.querySelectorAll("[data-c]").forEach((el) => el.onchange = () => { asignar(R.componentes, el.dataset.c, el.type === "number" ? Number(el.value) : el.value); regSucio(); repintar(); });
  document.querySelectorAll("[data-ev]").forEach((el) => el.onchange = () => {
    const [i, j, k] = el.dataset.ev.split("."), e = R.componentes[i].evaluaciones[j];
    if (k === "tarea_id") { e.tarea_id = el.value ? Number(el.value) : null; e.tarea = R.tareas.find((t) => t.id === e.tarea_id)?.titulo || null; if (e.tarea && /^(Práctica \d+|Evaluación \d+)$/.test(e.nombre)) e.nombre = e.tarea.slice(0, 80); }
    else e[k] = k === "peso" ? Math.max(Number(el.value) || 1, 0.1) : el.value;
    regSucio(); repintar();
  });
  document.querySelectorAll("[data-quitarcomp]").forEach((b) => b.onclick = () => { R.componentes.splice(Number(b.dataset.quitarcomp), 1); regSucio(); pintarRegistro(); });
  document.querySelectorAll("[data-quitarev]").forEach((b) => b.onclick = () => { const [i, j] = b.dataset.quitarev.split("."); R.componentes[i].evaluaciones.splice(j, 1); regSucio(); pintarRegistro(); });
  document.querySelectorAll("[data-addev]").forEach((b) => b.onclick = () => {
    const co = R.componentes[Number(b.dataset.addev)];
    co.evaluaciones.push({ id: regTmp--, nombre: `${co.nombre.replace(/e?s$/, "")} ${co.evaluaciones.length + 1}`.trim(), peso: 1, tarea_id: null });
    regSucio(); pintarRegistro();
  });
  document.querySelectorAll("[data-addtareas]").forEach((b) => b.onclick = () => {
    const usadas = new Set(R.componentes.flatMap((c) => c.evaluaciones.map((e) => e.tarea_id)));
    R.tareas.filter((t) => !usadas.has(t.id)).forEach((t) => R.componentes[Number(b.dataset.addtareas)].evaluaciones.push({ id: regTmp--, nombre: t.titulo.slice(0, 80), peso: 1, tarea_id: t.id, tarea: t.titulo }));
    regSucio(); pintarRegistro();
  });
  $("#plantilla") && ($("#plantilla").onclick = plantillaRegistro);
  $("#addComp") && ($("#addComp").onclick = () => { R.componentes.push({ id: regTmp--, nombre: "Nuevo componente", peso: 0, evaluaciones: [{ id: regTmp--, nombre: "Evaluación 1", peso: 1, tarea_id: null }] }); regSucio(); pintarRegistro(); });
  $("#cfgMin").onchange = (e) => { R.config.nota_minima = Number(e.target.value); regSucio(); repintar(); };
  $("#cfgCero").onchange = (e) => { R.config.vacias_cero = e.target.checked; regSucio(); repintar(); };
  $("#cfgRed").onchange = (e) => { R.config.redondear = e.target.checked; regSucio(); repintar(); };

  // alumnos
  $("#addAlu").onclick = () => { nuevoAlumno(); regSucio(); pintarRegistro(); const ins = document.querySelectorAll('[data-cc="1"]'); ins[ins.length - 1]?.focus(); };
  $("#pegarAlu").onclick = () => {
    const f = modal(`<h2>Pegar lista de alumnos</h2>
      <p class="muted" style="margin:0;font-size:14px">Copia desde Excel o escribe un alumno por línea: <b>Código</b> [tabulación] <b>Apellidos y nombres</b>. El código es opcional.
        Los que ya están (mismo código o nombre) no se repiten.</p>
      <textarea id="lista" rows="10" placeholder="2023222831&#9;MONTOYA ROSAS, RENZO JESÚS"></textarea>
      <div class="fila" style="justify-content:flex-end"><button class="btn" data-cerrar>Cancelar</button><button class="btn prim" id="ok">Agregar</button></div>`);
    f.querySelector("#ok").onclick = () => {
      const clave = (s) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase().replace(/\s+/g, " ").trim();
      const cods = new Set(R.alumnos.map((a) => (a.codigo || "").trim()).filter(Boolean)), noms = new Set(R.alumnos.map((a) => clave(a.nombres)));
      let n = 0;
      for (const linea of $("#lista").value.split(/\r?\n/)) {
        const partes = linea.split("\t").map((x) => x.trim()).filter(Boolean);
        if (!partes.length) continue;
        const [codigo, nombres] = partes.length > 1 && /^[\w-]{3,}$/.test(partes[0]) && /\d/.test(partes[0]) ? [partes[0], partes.slice(1).join(" ")] : ["", partes.join(" ")];
        if ((codigo && cods.has(codigo)) || noms.has(clave(nombres))) continue;
        nuevoAlumno(codigo, nombres); cods.add(codigo); noms.add(clave(nombres)); n++;
      }
      f.remove(); regSucio(); pintarRegistro(); aviso(`${n} alumno(s) agregado(s). Recuerda guardar.`);
    };
  };
  document.querySelectorAll("[data-quitaralu]").forEach((b) => b.onclick = () => {
    const a = R.alumnos[Number(b.dataset.quitaralu)];
    confirmar(`¿Quitar a «${a.nombres || "(sin nombre)"}» y sus notas del registro?`, async () => { R.alumnos.splice(Number(b.dataset.quitaralu), 1); regSucio(); pintarRegistro(); }, "Quitar");
  });

  // cuadrícula: escribir, pegar bloques desde Excel y Enter para bajar
  const cuerpo = $("#regCuerpo");
  if (!cuerpo) return;
  cuerpo.oninput = (e) => {
    const el = e.target;
    if (el.dataset.a) { const [r, k] = el.dataset.a.split("."); R.alumnos[r][k] = el.value; regSucio(); return; }
    if (!el.dataset.k) return;
    R.notas[el.dataset.k] = el.value.trim();
    const v = regNum(el.value);
    el.classList.toggle("mal", el.value.trim() !== "" && (v === null || Number.isNaN(v) || v < 0 || v > 20));
    el.classList.toggle("baja", v !== null && !Number.isNaN(v) && v < Number(R.config.nota_minima));
    regSucio();
    recalcularFila(R.alumnos[Number(el.dataset.r)]);
  };
  cuerpo.onkeydown = (e) => {
    if (e.key !== "Enter" || !e.target.dataset.cc) return;
    e.preventDefault();
    document.querySelector(`[data-r="${Number(e.target.dataset.r) + 1}"][data-cc="${e.target.dataset.cc}"]`)?.focus();
  };
  cuerpo.onpaste = (e) => {
    const el = e.target;
    if (!el.dataset.cc) return;
    const texto = (e.clipboardData || window.clipboardData).getData("text");
    if (!/[\t\n]/.test(texto.trim())) return;             // un solo valor: pegado normal
    e.preventDefault();
    const filas = texto.replace(/\r/g, "").replace(/\n+$/, "").split("\n").map((l) => l.split("\t"));
    const r0 = Number(el.dataset.r), c0 = Number(el.dataset.cc);
    const cols = ["codigo", "nombres", ...R.componentes.flatMap((co) => co.evaluaciones)];
    filas.forEach((vals, i) => {
      const a = R.alumnos[r0 + i] || nuevoAlumno();
      vals.forEach((v, j) => {
        const col = cols[c0 + j];
        if (!col) return;
        if (typeof col === "string") a[col] = v.trim();
        else R.notas[`${col.id}_${a.id}`] = v.trim().replace(",", ".");
      });
    });
    regSucio(); pintarRegistro();
    aviso(`Se pegaron ${filas.length} fila(s). Revisa y guarda.`);
  };
  // pintar en rojo las notas bajo la mínima al abrir
  cuerpo.querySelectorAll("input.nota").forEach((el) => { const v = regNum(el.value); el.classList.toggle("baja", v !== null && v < Number(R.config.nota_minima)); });

  $("#regGuardar").onclick = async () => {
    try {
      S.reg = await api(`/cursos/${R.curso.id}/registro`, { method: "PUT", body: { config: R.config, componentes: R.componentes, alumnos: R.alumnos, notas: R.notas } });
      S.regSucio = false; pintarRegistro(); aviso("Registro guardado.");
    } catch (err) { aviso(err.message, true); }
  };
  document.querySelectorAll("#regExcel, #regExcelStd").forEach((a) => a.onclick = exigirGuardado);
}

// Evita descargar el Excel con cambios del registro sin guardar
function exigirGuardado(ev) { if (S.regSucio) { ev.preventDefault(); aviso("Guarda primero: el Excel se genera con lo guardado.", true); } }

// ---- 3 · Descargar notas: listado del curso y su Excel
async function vistaDescargas(cid, desdeTarea) {
  S.curso = S.cursos.find((c) => c.id === cid) || S.curso;
  S.reg = await api(`/cursos/${cid}/registro`);
  S.regSucio = false;
  if (!S.reg.alumnos.some((a) => a.demo) && leer(`rb_demo_${cid}`) !== "1") {      // datos de demostración por defecto (una vez)
    try { S.reg = await api(`/cursos/${cid}/registro/demo`, { method: "POST" }); guardar(`rb_demo_${cid}`, "1"); } catch { /* se muestra sin demo */ }
  }
  S.regPintar = () => pintarDescargas(desdeTarea);
  pintarDescargas(desdeTarea);
}

function pintarDescargas(desdeTarea) {
  const R = S.reg, cu = R.curso, comps = R.componentes;
  const filtro = S.descFiltro || "todos", orden = S.descOrden || "nombre";
  const todas = R.alumnos.map((a) => ({ a, f: regFila(a) }));
  const fins = todas.map((x) => x.f.fin).filter((v) => v !== null);
  const apr = todas.filter((x) => x.f.cond === "Aprobado").length, des = todas.filter((x) => x.f.cond === "Desaprobado").length;
  const nota = (x) => (x.f.fin ?? -1);
  const filas = todas.filter((x) => filtro === "todos" || x.f.cond === (filtro === "apr" ? "Aprobado" : "Desaprobado"))
    .sort((x, y) => (orden === "nota" ? nota(y) - nota(x) : orden === "nota-" ? nota(x) - nota(y) : x.a.nombres.localeCompare(y.a.nombres)));
  const xlsx = archivoUrl(`/cursos/${cu.id}/registro.xlsx`);
  const cab = desdeTarea ? cabTarea("descargar")
    : `<div class="cab"><div><div class="migas"><a href="#/curso/${cu.id}">${esc(cu.nombre)}</a> › Descargar notas</div><h1>Descargar notas</h1>
        <div class="muted">${esc([cu.codigo, cu.periodo].filter(Boolean).join(" · "))}</div></div></div>`;
  const nv = (v) => (v === null || v === undefined ? '<span class="muted">—</span>' : num(v));
  const thComp = comps.map((co) => `<th>${esc(co.nombre)}<small>${num(co.peso)} %</small></th>`).join("");
  const tdComp = (a, f) => comps.map((co, i) => `<td title="${esc(co.evaluaciones.map((e) => `${e.nombre}: ${regValor(e, a) ?? "—"}`).join("\n"))}">${nv(f.proms[i] === null ? null : Math.round(f.proms[i] * 100) / 100)}</td>`).join("");
  const kpi = (id, valor, txt, clase = "") => `<button class="kpi ${clase} ${filtro === id ? "on" : ""}" data-filtro="${id}"><b>${valor}</b><span>${txt}</span></button>`;
  const flecha = orden === "nota" ? " ↓" : orden === "nota-" ? " ↑" : "";
  const tabla = !comps.length
    ? `<div class="vacio" style="padding:18px">Este curso aún no tiene registro de notas. <a class="btn" href="#/curso/${cu.id}/registro">Armar el registro</a></div>`
    : `<div class="reg-tabla"><table class="reg desc"><thead><tr><th>Código</th><th class="izq ord" data-orden="nombre">Alumno${orden === "nombre" ? " ↓" : ""}</th>${thComp}
        <th>Promedio</th><th class="ord" data-orden="${orden === "nota" ? "nota-" : "nota"}" title="Ordenar por nota">Nota final${flecha}</th><th>Condición</th></tr></thead>
        <tbody>${filas.map(({ a, f }) => `<tr class="${f.cond === "Desaprobado" ? "desap" : ""}" data-q="${esc(`${a.codigo || ""} ${a.nombres}`.toLowerCase())}"><td class="cod">${esc(a.codigo || "—")}</td>
          <td class="izq">${esc(a.nombres)}</td>${tdComp(a, f)}<td>${nv(f.pp === null ? null : Math.round(f.pp * 100) / 100)}</td><td class="fin">${f.fin ?? ""}</td>
          <td>${chipCond(f.cond)}</td></tr>`).join("") || '<tr><td colspan="99" class="vacio">No hay alumnos en esta vista.</td></tr>'}</tbody></table></div>`;

  shell(`${cab}
    <section class="card desc-sec"><div class="sil-tit"><h2>Notas del curso</h2></div>
      <div class="kpis">${kpi("todos", R.alumnos.length, "alumnos")}${kpi("apr", apr, "aprobados", "ok")}${kpi("des", des, "desaprobados", "mal")}
        <div class="kpi fijo"><b>${fins.length ? num(fins.reduce((x, y) => x + y, 0) / fins.length) : "—"}</b><span>promedio</span></div></div>
      ${comps.length ? `<div class="fila desc-barra"><input type="search" id="descBuscar" placeholder="Buscar alumno o código…" value="${esc(S.descBuscar || "")}">
      </div>` : ""}
      ${tabla}
      <div class="fila"><a class="btn prim" href="${xlsx}&formato=estandar" data-tip="Con fórmulas y la hoja «Pesos» editable">Descargar Excel</a></div></section>`);
  if (desdeTarea) enlazarCabTarea();
  const repintar = () => pintarDescargas(desdeTarea);
  document.querySelectorAll("[data-filtro]").forEach((b) => b.onclick = () => { S.descFiltro = b.dataset.filtro; repintar(); });
  document.querySelectorAll("[data-orden]").forEach((th) => th.onclick = () => { S.descOrden = th.dataset.orden; repintar(); });
  const buscar = $("#descBuscar");
  const aplicarBusqueda = () => {
    const q = (buscar?.value || "").trim().toLowerCase();
    S.descBuscar = q;
    document.querySelectorAll("tr[data-q]").forEach((tr) => { tr.hidden = !!q && !tr.dataset.q.includes(q); });
  };
  if (buscar) { buscar.oninput = aplicarBusqueda; aplicarBusqueda(); }
}

// ---- Enrutador
async function abrirTarea(id, sub, eid) {
  if (S.tarea?.id !== id) { S.edit = null; S.sucio = false; S.verGuia = false; S.instrucciones = ""; S.entregas = []; }
  S.tarea = await api(`/tareas/${id}`);
  S.curso = S.cursos.find((c) => c.id === S.tarea.curso_id) || S.curso;
  if (S.tarea.rubrica?.instrucciones && !S.instrucciones) S.instrucciones = S.tarea.rubrica.instrucciones;
  if (sub === "notas" && eid) return vistaRevision(eid);
  if (sub === "descargar") return vistaDescargas(S.tarea.curso_id, true);
  return sub === "notas" ? vistaNotas() : vistaRubrica();
}

async function ruta() {
  if (!S.token) return pintarLogin();
  try {
    if (!S.ia) S.ia = (await api("/estado")).ia;
    S.cursos = await api("/cursos");
    const [, vista, id, sub, eid] = location.hash.split("/");
    if (vista === "tarea") return await abrirTarea(Number(id), sub || "rubrica", Number(eid) || null);
    if (vista === "curso" && sub === "registro") return await vistaRegistro(Number(id));
    if (vista === "curso" && sub === "descargar") return await vistaDescargas(Number(id), false);
    await vistaCurso(Number(id));
  } catch (e) {
    if (S.token) shell(`<div class="card vacio">${esc(e.message)}<br><br><a class="btn" href="#">Volver al inicio</a></div>`);
  }
}

// ---- Íconos automáticos en los botones (según su texto)
const REGLAS_ICONO = [
  [/^\+\s*/, "mas", true],
  [/Eliminar|^Quitar/, "basura"],
  [/^Calificar/, "checkc"],
  [/^Rehacer|^Regenerar|^Reescribir/, "recargar"],
  [/^Generar|con IA/, "doc"],
  [/^Publicar/, "checkc"],
  [/^Confirmar nota/, "check"],
  [/^Guardar/, "guardar"],
  [/Registro de notas|^Armar el registro/, "tabla"],
  [/Descargar|Excel|^Word|CSV/, "bajar"],
  [/^Editar|^Reabrir/, "lapiz"],
  [/^Volver a detectar/, "recargar"],
  [/^Deshacer/, "deshacer"],
  [/^Pegar lista/, "portapapeles"],
  [/^Usar plantilla|^Usar el formato/, "doc"],
];
function decorarBotones(raiz) {
  raiz.querySelectorAll?.(".btn:not([data-sin-ico])").forEach((b) => {
    if (b.querySelector("svg") || b.classList.contains("link") || b.tagName === "SELECT") return;
    const txt = b.textContent.trim();
    if (txt.length < 2) return;
    for (const [re, nombre, quitar] of REGLAS_ICONO) {
      if (!re.test(txt)) continue;
      if (quitar) {
        const nodo = [...b.childNodes].find((n) => n.nodeType === 3 && n.textContent.trim());
        if (nodo) nodo.textContent = nodo.textContent.replace(/^\s*\+\s*/, "");
      }
      b.insertAdjacentHTML("afterbegin", ic(nombre));
      return;
    }
  });
}
let decorando = false;
new MutationObserver(() => {
  if (decorando) return;
  decorando = true;
  requestAnimationFrame(() => { decorarBotones(document.body); decorando = false; });
}).observe(document.body, { childList: true, subtree: true });

window.addEventListener("hashchange", () => {
  if (S.sucio && S.edit && !confirm("Tienes cambios sin guardar en la rúbrica. ¿Salir igual?")) return;
  if (S.regSucio && location.hash !== `#/curso/${S.reg?.curso.id}/registro` && !confirm("Tienes cambios sin guardar en el registro de notas. ¿Salir igual?")) return;
  if (location.hash !== `#/curso/${S.reg?.curso.id}/registro`) S.regSucio = false;
  S.sucio = false;
  ruta();
});
ruta();
