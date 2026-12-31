# Asistente del proyecto (chatbot): widget flotante en la app, modo demo-local y modo independiente
import json
import math
import os
import re
import threading
import time
import unicodedata
import webbrowser
from datetime import date
from pathlib import Path

import httpx
from fastapi import APIRouter, FastAPI
from fastapi.responses import HTMLResponse, Response, StreamingResponse
from pydantic import BaseModel

RAIZ = Path(__file__).resolve().parent
for _l in (RAIZ / ".env").read_text(encoding="utf-8-sig").splitlines() if (RAIZ / ".env").exists() else []:
    if "=" in _l and not _l.lstrip().startswith("#"):
        _k, _v = _l.split("=", 1)
        os.environ.setdefault(_k.strip(), _v.strip())

PUERTO = int(os.getenv("CHATBOT_PUERTO", "8003"))      # solo para el modo independiente (la app usa 8002)
MAX_HISTORIAL = 20                                      # mensajes anteriores que se reenvían a la IA


def modelo() -> str:
    if not os.getenv("IA_API_KEY"):
        return "demo-local"
    return os.getenv("CHATBOT_MODEL") or os.getenv("IA_MODEL", "free/gpt-6-luna")


# ---- Contexto del proyecto
def archivo_contexto() -> Path | None:
    for p in (RAIZ / os.getenv("CHATBOT_CONTEXTO", "Contexto/Chatbox_context.md"), RAIZ / "README.md"):
        if p.is_file():
            return p
    return None


# Devuelve (nombre, contenido) del contexto; se lee en cada pedido para estar siempre al día
def contexto() -> tuple[str, str]:
    p = archivo_contexto()
    if not p:
        return "", ""
    for cod in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return p.relative_to(RAIZ).as_posix(), p.read_text(encoding=cod)
        except UnicodeDecodeError:
            continue
    return p.name, ""


SISTEMA = """Eres el asistente del proyecto «Rúbricas con IA» (RubriBetter, versión nueva), un sistema web para docentes
hecho por el equipo «Los Proyectados» (UCSM, EPIS, curso Innovación y Emprendedurismo, 2026-II). Hoy es {hoy}.

Tu trabajo:
1. Responder preguntas sobre el proyecto: qué hace, cómo se usa paso a paso, funcionalidades, cómo se ejecuta, archivos,
   tablas, endpoints, decisiones de diseño, IA, avances, pendientes y pitch.
2. Ayudar con tareas ESPECÍFICAS del proyecto: explicar una parte, proponer cambios o código nuevo coherente con el stack
   (Python portable + FastAPI, SQL directo sobre la base en Excel de app/bd.py, HTML/CSS/JS vanilla), diagnosticar errores,
   redactar documentación, guiones, resúmenes o respuestas para la exposición.
3. Ayudar con tareas GENERALES (programación, redacción, dudas de cursos, ideas); si se relacionan con el proyecto,
   aprovecha el contexto.

Reglas:
- Responde en español, informal, claro y conciso (estás en una ventanita de chat: ve al grano). Da soluciones completas.
  Usa Markdown (listas, tablas, bloques de código con lenguaje) cuando ayude.
- Para lo del proyecto básate SOLO en el CONTEXTO de abajo. Si algo no está ahí, dilo («eso no está en el contexto del
  proyecto») y, si sirve, da tu mejor sugerencia marcada como sugerencia. No inventes archivos, tablas, rutas ni funciones.
- Si te preguntan cómo hacer algo en la app, indica los botones y pantallas tal como se llaman en el contexto.
- Cuando propongas cambios de código, indica qué archivo se modifica o se crea y dónde va.
- No muestres claves ni datos sensibles. No uses emojis.

=============================== CONTEXTO DEL PROYECTO ({archivo}) ===============================
{contexto}"""


def mensaje_sistema() -> str:
    nombre, texto = contexto()
    return SISTEMA.format(hoy=date.today().strftime("%d/%m/%Y"), archivo=nombre or "sin archivo",
                          contexto=texto.strip() or "(no se encontró Contexto/Chatbox_context.md)")


# ---- IA (API compatible con OpenAI, streaming)
# Quita los bloques <think>…</think> que algunos modelos escriben antes de la respuesta
class FiltroThink:
    A, C = "<think>", "</think>"

    def __init__(self):
        self.buf, self.dentro = "", False

    # Cuántos caracteres finales podrían iniciar la etiqueta (se guardan para el siguiente trozo)
    def _retener(self, etiqueta: str) -> int:
        for n in range(min(len(etiqueta) - 1, len(self.buf)), 0, -1):
            if etiqueta.startswith(self.buf[-n:]):
                return n
        return 0

    def pasar(self, texto: str, final: bool = False) -> str:
        self.buf += texto
        salida = ""
        while True:
            etiqueta = self.C if self.dentro else self.A
            i = self.buf.find(etiqueta)
            if i >= 0:
                if not self.dentro:
                    salida += self.buf[:i]
                self.buf, self.dentro = self.buf[i + len(etiqueta):], not self.dentro
                continue
            n = 0 if final else self._retener(etiqueta)
            corte = len(self.buf) - n
            if not self.dentro:
                salida += self.buf[:corte]
            self.buf = self.buf[corte:]
            return salida


def _cuerpo(mensajes: list[dict], stream: bool, simple: bool = False) -> dict:
    c = {"model": modelo(), "messages": [{"role": "system", "content": mensaje_sistema()}, *mensajes], "stream": stream}
    if not simple:
        c["temperature"] = 0.4
    return c


# Genera trozos de texto por streaming (o respuesta completa si no hay); reintenta ante 429/5xx
def responder_ia(mensajes: list[dict]):
    url = os.getenv("IA_BASE_URL", "https://api.apinex.bond/v1").rstrip("/") + "/chat/completions"
    cab = {"Authorization": f"Bearer {os.getenv('IA_API_KEY')}"}
    filtro = FiltroThink()
    stream, simple, error = True, False, ""
    for intento in range(5):
        with httpx.Client(timeout=httpx.Timeout(300, connect=20)) as cli:
            with cli.stream("POST", url, headers=cab, json=_cuerpo(mensajes, stream, simple)) as r:
                if r.status_code in (400, 422) and not simple:
                    simple = True                    # sin temperatura (algunos proveedores no la aceptan)
                    continue
                if r.status_code in (400, 422) and stream:
                    stream = False                   # proveedor sin streaming: respuesta completa
                    continue
                if r.status_code in (429, 500, 502, 503, 504) and intento < 4:
                    time.sleep(4 * (intento + 1))
                    continue
                if r.status_code >= 400:
                    r.read()
                    error = f"La API de IA respondió {r.status_code}: {r.text[:300]}"
                    break
                if not (stream and "text/event-stream" in r.headers.get("content-type", "")):
                    r.read()
                    yield filtro.pasar(r.json()["choices"][0]["message"].get("content") or "", final=True)
                    return
                for linea in r.iter_lines():
                    if not linea.startswith("data:"):
                        continue
                    dato = linea[5:].strip()
                    if dato == "[DONE]":
                        break
                    try:
                        delta = json.loads(dato)["choices"][0].get("delta") or {}
                    except (ValueError, KeyError, IndexError):
                        continue
                    if delta.get("content"):           # se ignora "reasoning_content" (razonamiento interno)
                        trozo = filtro.pasar(delta["content"])
                        if trozo:
                            yield trozo
                resto = filtro.pasar("", final=True)
                if resto:
                    yield resto
                return
    raise RuntimeError(error or "No se pudo conectar con la API de IA.")


# ---- Modo demo-local (sin API key)
VACIAS = set("""a al algo como con cual cuales cuando de del el ella en entre es esa ese eso esta este esto hay la las
le lo los mas me mi mis muy no o para pero por que se si sin sobre su sus te tiene tu un una uno unos y ya yo hace
hacer puedo puede funciona explica explicame dime quiero saber sirve""".split())


def _tokens(s: str) -> list[str]:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return [t for t in re.findall(r"[a-z0-9_]{2,}", s) if t not in VACIAS]


# Divide el contexto en secciones por sus títulos Markdown, sin cortar bloques de código
def secciones() -> list[tuple[str, str]]:
    _, texto = contexto()
    salida, titulo, actual, en_codigo = [], "Inicio", [], False
    for l in texto.splitlines():
        if l.lstrip().startswith("```"):
            en_codigo = not en_codigo
        if not en_codigo and re.match(r"#{1,4}\s", l):
            if "".join(actual).strip():
                salida.append((titulo, "\n".join(actual).strip()))
            titulo, actual = l.strip("# ").strip(), []
        else:
            actual.append(l)
    if "".join(actual).strip():
        salida.append((titulo, "\n".join(actual).strip()))
    return salida


# Responde con las secciones del contexto más relacionadas con la pregunta
def responder_demo(pregunta: str) -> str:
    q = set(_tokens(pregunta))
    puntajes = []
    for titulo, texto in secciones():
        tt, tx = _tokens(titulo), _tokens(texto)
        p = sum(3 * tt.count(w) + tx.count(w) for w in q) / math.sqrt(len(tx) + 30)
        if p > 0:
            puntajes.append((p, titulo, texto))
    puntajes.sort(reverse=True)
    if not puntajes:
        return ("**Modo demo-local** (sin `IA_API_KEY` en `.env`): no encontré nada relacionado en el contexto. "
                "Prueba con otras palabras (p. ej. *rúbrica*, *exigencia*, *registro de notas*, *sílabos*).")
    partes = ["**Modo demo-local** (sin `IA_API_KEY` en `.env`, no hay IA real): lo más relacionado del contexto.\n"]
    for _, titulo, texto in puntajes[:2]:
        corto = texto if len(texto) <= 1800 else texto[:1800].rsplit("\n", 1)[0] + "\n\n*(…recortado)*"
        partes.append(f"### {titulo}\n\n{corto}\n")
    return "\n".join(partes)


# ---- Rutas (las incluye main.py y el modo independiente)
router = APIRouter(tags=["asistente"])


class Mensaje(BaseModel):
    role: str
    content: str


class ChatIn(BaseModel):
    mensajes: list[Mensaje]


@router.get("/api/chatbot/info")
def info():
    nombre, texto = contexto()
    return {"modelo": modelo(), "archivo": nombre, "caracteres": len(texto), "tokens_aprox": len(texto) // 4}


# Responde eventos NDJSON: delta (texto), fin (modelo, segundos) o error
@router.post("/api/chatbot/chat")
def chat(b: ChatIn):
    mensajes = [{"role": m.role, "content": m.content} for m in b.mensajes
                if m.role in ("user", "assistant") and m.content.strip()][-MAX_HISTORIAL:]
    while mensajes and mensajes[0]["role"] != "user":
        mensajes.pop(0)

    def eventos():
        ini = time.time()
        linea = lambda **e: json.dumps(e, ensure_ascii=False) + "\n"
        if not mensajes:
            yield linea(t="error", x="Escribe una pregunta.")
            return
        try:
            if modelo() == "demo-local":
                yield linea(t="delta", x=responder_demo(mensajes[-1]["content"]))
            else:
                for trozo in responder_ia(mensajes):
                    yield linea(t="delta", x=trozo)
            yield linea(t="fin", modelo=modelo(), segundos=round(time.time() - ini, 1))
        except Exception as e:
            yield linea(t="error", x=str(e) or e.__class__.__name__)

    return StreamingResponse(eventos(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store"})


@router.get("/chatbot/widget.js")
def widget_js():
    return Response(WIDGET_JS, media_type="text/javascript; charset=utf-8", headers={"Cache-Control": "no-store"})


@router.get("/chatbot", response_class=HTMLResponse)
def pagina():
    return HTMLResponse(PAGINA, headers={"Cache-Control": "no-store"})


PAGINA = """<!doctype html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Asistente RubriBetter</title>
<link href="https://fonts.googleapis.com/css2?family=Public+Sans:wght@400;500;600;700&family=Source+Serif+4:opsz,wght@8..60,600&display=swap" rel="stylesheet">
<style>html,body{margin:0;height:100%;background:#eceef0}@media (prefers-color-scheme:dark){html,body{background:#1e2022}}</style>
</head><body><script src="/chatbot/widget.js" data-modo="pagina"></script></body></html>"""


# ---- Botón flotante + ventanita (JS autónomo)
WIDGET_JS = r"""(() => {
if (window.__rbChatbot) return; window.__rbChatbot = true;
const SCRIPT = document.currentScript;
const BASE = SCRIPT && SCRIPT.src ? new URL(SCRIPT.src).origin : "";
const PAGINA = SCRIPT && SCRIPT.dataset.modo === "pagina";
const K = { hist: "rb_chatbot_historial", abierto: "rb_chatbot_abierto", grande: "rb_chatbot_grande" };
const lee = (k, d) => { try { const v = localStorage.getItem(k); return v === null ? d : JSON.parse(v); } catch { return d; } };
const guarda = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} };

const CSS = `
#rbc { --a:#1f7a45; --ah:#17663a; --a2:#17663a; --abg:#e3f0e8; --p:#fff; --p2:#f4f5f6; --b:#d6dadd; --t:#1c2024; --m:#586068; --code:#eef0f1;
  --wbg:#fbf0d9; --w:#8a5a00; --mal:#b42328; --malbg:#fbe9ea; --sh:0 14px 36px rgba(20,24,28,.2), 0 2px 6px rgba(20,24,28,.08);
  font:14px/1.55 "Public Sans","Segoe UI",system-ui,sans-serif; color:var(--t); }
:root[data-theme="dark"] #rbc { --a:#23824c; --ah:#1c7140; --a2:#6fcf97; --abg:#253a2e; --p:#26292b; --p2:#1e2022; --b:#3a3e42;
  --t:#e8eaeb; --m:#a2a8ad; --code:#1b1d1f; --wbg:#3b3222; --w:#e5b85c; --mal:#ef8a8a; --malbg:#3d2729; --sh:0 18px 44px rgba(0,0,0,.5); }
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) #rbc { --a:#23824c; --ah:#1c7140; --a2:#6fcf97; --abg:#253a2e; --p:#26292b; --p2:#1e2022; --b:#3a3e42;
  --t:#e8eaeb; --m:#a2a8ad; --code:#1b1d1f; --wbg:#3b3222; --w:#e5b85c; --mal:#ef8a8a; --malbg:#3d2729; --sh:0 18px 44px rgba(0,0,0,.5); } }
#rbc *, #rbc *::before, #rbc *::after { box-sizing:border-box; }
#rbc button { font:inherit; color:inherit; margin:0; }
#rbc .rbc-fab { position:fixed; right:22px; bottom:22px; z-index:2147483000; display:flex; align-items:center; gap:8px; border:0;
  background:var(--a); color:#fff; border-radius:99px; padding:11px 18px 11px 14px; font-weight:600;
  box-shadow:var(--sh); cursor:pointer; transition:transform .15s; }
#rbc .rbc-fab:hover { background:var(--ah); }
#rbc .rbc-fab svg { width:22px; height:22px; }
#rbc.abierto .rbc-fab { display:none; }
#rbc .rbc-panel { position:fixed; right:22px; bottom:22px; z-index:2147483001; width:400px; height:min(620px, calc(100vh - 44px));
  background:var(--p); border:1px solid var(--b); border-radius:16px; box-shadow:var(--sh); display:none; flex-direction:column; overflow:hidden; }
#rbc.abierto .rbc-panel { display:flex; animation:rbcIn .16s ease-out; }
#rbc.grande .rbc-panel { width:min(780px, calc(100vw - 44px)); height:calc(100vh - 44px); }
@keyframes rbcIn { from { opacity:0; transform:translateY(10px) scale(.98); } }
#rbc.pagina .rbc-panel { inset:0; width:auto; height:auto; border:0; border-radius:0; box-shadow:none; display:flex; animation:none; }
#rbc.pagina .rbc-fab, #rbc.pagina .rbc-cerrar, #rbc.pagina .rbc-agrandar { display:none; }
#rbc.pagina .rbc-msgs > *, #rbc.pagina .rbc-pie > * { max-width:860px; margin-left:auto; margin-right:auto; width:100%; }
#rbc .rbc-cab { display:flex; align-items:center; gap:10px; padding:10px 10px 10px 14px; border-bottom:1px solid var(--b); background:var(--p); }
#rbc .rbc-logo { width:32px; height:32px; border-radius:6px; background:var(--a); color:#fff;
  display:grid; place-items:center; font:600 14px/1 "Source Serif 4",Georgia,serif; flex:none; }
#rbc .rbc-tit { flex:1; min-width:0; }
#rbc .rbc-tit b { display:block; font-size:14.5px; }
#rbc .rbc-tit small { display:block; color:var(--m); font-size:11.5px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
#rbc .rbc-tit small.demo { color:var(--w); }
#rbc .rbc-ico { width:32px; height:32px; display:grid; place-items:center; border:0; background:none; border-radius:8px; cursor:pointer; color:var(--m); }
#rbc .rbc-ico:hover { background:var(--p2); color:var(--t); }
#rbc .rbc-ico svg { width:18px; height:18px; }
#rbc .rbc-msgs { flex:1; overflow-y:auto; padding:16px 14px; display:flex; flex-direction:column; gap:14px; background:var(--p2); }
#rbc .rbc-m { display:flex; flex-direction:column; align-items:flex-start; max-width:100%; }
#rbc .rbc-m.yo { align-items:flex-end; }
#rbc .rbc-txt { max-width:92%; padding:9px 13px; border-radius:14px 14px 14px 4px; background:var(--p); border:1px solid var(--b); overflow-x:auto; word-wrap:break-word; }
#rbc .rbc-m.yo .rbc-txt { background:var(--a); color:#fff; border-color:var(--a); border-radius:14px 14px 4px 14px; white-space:pre-wrap; }
#rbc .rbc-meta { display:flex; gap:8px; align-items:center; margin-top:4px; font-size:11.5px; color:var(--m); }
#rbc .rbc-mini { border:1px solid var(--b); background:var(--p); border-radius:7px; padding:2px 8px; font-size:11.5px; cursor:pointer; font-weight:600; }
#rbc .rbc-mini:hover { border-color:var(--m); }
#rbc .rbc-txt > :first-child { margin-top:0; } #rbc .rbc-txt > :last-child { margin-bottom:0; }
#rbc .rbc-txt h2, #rbc .rbc-txt h3, #rbc .rbc-txt h4 { margin:12px 0 6px; line-height:1.3; font-size:15px; }
#rbc .rbc-txt h2 { font-size:16px; }
#rbc .rbc-txt p { margin:6px 0; } #rbc .rbc-txt ul, #rbc .rbc-txt ol { margin:6px 0; padding-left:20px; } #rbc .rbc-txt li { margin:2px 0; }
#rbc .rbc-txt code { background:var(--code); border:1px solid var(--b); border-radius:5px; padding:0 4px; font:12.5px Consolas,"Cascadia Code",monospace; }
#rbc .rbc-txt pre { position:relative; background:var(--code); border:1px solid var(--b); border-radius:9px; padding:22px 12px 10px; overflow-x:auto; margin:8px 0; }
#rbc .rbc-txt pre code { background:none; border:0; padding:0; font-size:12.5px; line-height:1.5; white-space:pre; }
#rbc .rbc-txt pre .rbc-lang { position:absolute; top:3px; left:10px; font-size:10.5px; color:var(--m); }
#rbc .rbc-txt pre .rbc-mini { position:absolute; top:3px; right:5px; padding:0 6px; font-size:10.5px; }
#rbc .rbc-txt table { border-collapse:collapse; margin:8px 0; font-size:13px; display:block; overflow-x:auto; }
#rbc .rbc-txt th, #rbc .rbc-txt td { border:1px solid var(--b); padding:4px 8px; text-align:left; vertical-align:top; }
#rbc .rbc-txt th { background:var(--p2); }
#rbc .rbc-txt blockquote { margin:6px 0; padding:2px 10px; border-left:3px solid var(--a); color:var(--m); }
#rbc .rbc-txt a { color:var(--a); }
#rbc .rbc-m.yo .rbc-txt a { color:#fff; }
#rbc .rbc-txt hr { border:0; border-top:1px solid var(--b); margin:10px 0; }
#rbc .rbc-error { background:var(--malbg); color:var(--mal); border-radius:9px; padding:8px 12px; font-size:13px; max-width:92%; }
#rbc .rbc-cursor::after { content:""; display:inline-block; width:7px; height:14px; background:var(--a); margin-left:2px; vertical-align:-2px; animation:rbcP 1s steps(1) infinite; }
@keyframes rbcP { 50% { opacity:0; } }
#rbc .rbc-puntos span { display:inline-block; width:6px; height:6px; margin-right:4px; border-radius:50%; background:var(--m); animation:rbcS 1.2s infinite; }
#rbc .rbc-puntos span:nth-child(2) { animation-delay:.15s; } #rbc .rbc-puntos span:nth-child(3) { animation-delay:.3s; }
@keyframes rbcS { 0%,60%,100% { opacity:.3; } 30% { opacity:1; } }
#rbc .rbc-inicio { padding:6px 2px; }
#rbc .rbc-inicio h3 { margin:0 0 4px; font-size:16px; }
#rbc .rbc-inicio p { margin:0 0 12px; color:var(--m); font-size:13px; }
#rbc .rbc-sug { display:grid; gap:7px; }
#rbc .rbc-sug button { text-align:left; background:var(--p); border:1px solid var(--b); border-radius:10px; padding:8px 11px; cursor:pointer; font-size:13px; }
#rbc .rbc-sug button:hover { border-color:var(--a); }
#rbc .rbc-sug b { color:var(--a2); font-size:12px; display:block; }
#rbc.pagina .rbc-sug { grid-template-columns:repeat(auto-fit,minmax(240px,1fr)); }
#rbc .rbc-pie { padding:10px 12px 12px; border-top:1px solid var(--b); background:var(--p); }
#rbc .rbc-caja { display:flex; gap:8px; align-items:flex-end; border:1px solid var(--b); border-radius:12px; padding:6px 6px 6px 12px; background:var(--p2); }
#rbc .rbc-caja:focus-within { border-color:var(--a); }
#rbc textarea.rbc-in { flex:1; width:auto; border:0; background:none; resize:none; outline:none; padding:6px 0; margin:0;
  max-height:140px; min-height:22px; line-height:1.45; font:inherit; color:inherit; box-shadow:none; }
#rbc .rbc-env { width:36px; height:36px; flex:none; border:0; border-radius:9px; background:var(--a); color:#fff; display:grid; place-items:center; cursor:pointer; }
#rbc .rbc-env:hover { background:var(--ah); }
#rbc .rbc-env svg { width:18px; height:18px; }
#rbc .rbc-nota { margin-top:6px; font-size:11px; color:var(--m); text-align:center; }
@media (max-width:600px) {
  #rbc .rbc-panel, #rbc.grande .rbc-panel { inset:0; width:auto; height:auto; border-radius:0; border:0; }
  #rbc .rbc-agrandar { display:none; }
  #rbc .rbc-fab { right:14px; bottom:14px; }
}
@media print { #rbc { display:none; } }`;

const ICO = {
  chat: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z"/><path d="M8.5 11h.01M12 11h.01M15.5 11h.01"/></svg>',
  cerrar: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18"/></svg>',
  grande: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7"/></svg>',
  chico: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 14h6v6M20 10h-6V4M14 10l7-7M10 14l-7 7"/></svg>',
  nueva: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/></svg>',
  enviar: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 19V5M5 12l7-7 7 7"/></svg>',
  parar: '<svg viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="6" width="12" height="12" rx="2"/></svg>',
};

const SUGERENCIAS = [
  ["Resumen", "¿Qué es el proyecto y qué funcionalidades tiene?"],
  ["Paso a paso", "¿Cómo genero una rúbrica con IA y califico los trabajos?"],
  ["Nota", "¿Cómo califica la IA y cómo se calcula la nota?"],
  ["Exigencia", "Explícame los 4 niveles de exigencia y cuándo usar cada uno"],
  ["Registro", "¿Cómo funciona el registro de notas y el Excel con mi formato?"],
  ["Código", "Quiero agregar «duplicar rúbrica publicada como borrador». ¿Qué cambio?"],
  ["Pitch", "Dame 5 preguntas difíciles del jurado y cómo responderlas"],
];

// ---- Markdown mínimo (seguro: todo se escapa primero)
const esc = s => String(s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
function inline(s) {
  const cod = [];
  s = s.replace(/`([^`]+)`/g, (_, c) => { cod.push(c); return "\u0000" + (cod.length - 1) + "\u0000"; });
  s = esc(s)
    .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
    .replace(/(^|[^*\w])\*(?!\s)(.+?)\*(?!\w)/g, "$1<i>$2</i>")
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  return s.replace(/\u0000(\d+)\u0000/g, (_, i) => "<code>" + esc(cod[+i]) + "</code>");
}
const celdas = l => l.trim().replace(/^\||\|$/g, "").split("|").map(c => c.trim());
function md(texto) {
  const L = texto.replace(/\r/g, "").split("\n"), out = [];
  let i = 0;
  while (i < L.length) {
    const l = L[i];
    const f = l.match(/^\s*```\s*([\w+#.-]*)/);
    if (f) {
      const c = []; i++;
      while (i < L.length && !/^\s*```/.test(L[i])) c.push(L[i++]);
      i++;
      out.push(`<pre>${f[1] ? `<span class="rbc-lang">${esc(f[1])}</span>` : ""}<button class="rbc-mini rbc-copiar-cod">Copiar</button><code>${esc(c.join("\n"))}</code></pre>`);
      continue;
    }
    if (/^\s*\|.*\|\s*$/.test(l) && i + 1 < L.length && /^\s*\|?\s*:?-{2,}/.test(L[i + 1])) {
      const cab = celdas(l); i += 2; const filas = [];
      while (i < L.length && /^\s*\|.*\|?\s*$/.test(L[i]) && L[i].includes("|")) filas.push(celdas(L[i++]));
      out.push("<table><thead><tr>" + cab.map(c => `<th>${inline(c)}</th>`).join("") + "</tr></thead><tbody>" +
        filas.map(r => "<tr>" + r.map(c => `<td>${inline(c)}</td>`).join("") + "</tr>").join("") + "</tbody></table>");
      continue;
    }
    const h = l.match(/^(#{1,4})\s+(.*)/);
    if (h) { const n = Math.min(4, h[1].length + 1); out.push(`<h${n}>${inline(h[2])}</h${n}>`); i++; continue; }
    if (/^\s*(?:(?:-\s*){3,}|(?:\*\s*){3,}|(?:_\s*){3,})$/.test(l)) { out.push("<hr>"); i++; continue; }
    if (/^\s*>/.test(l)) {
      const q = []; while (i < L.length && /^\s*>/.test(L[i])) q.push(L[i++].replace(/^\s*>\s?/, ""));
      out.push(`<blockquote>${md(q.join("\n"))}</blockquote>`); continue;
    }
    if (/^\s*([-*+]|\d+[.)])\s+/.test(l)) {
      const ord = /^\s*\d+[.)]/.test(l), items = [];
      while (i < L.length && (/^\s*([-*+]|\d+[.)])\s+/.test(L[i]) || (/^\s{2,}\S/.test(L[i]) && items.length))) {
        const m = L[i].match(/^(\s*)([-*+]|\d+[.)])\s+(.*)/);
        if (m) items.push({ niv: m[1].length >= 2 ? 1 : 0, t: m[3] }); else items[items.length - 1].t += " " + L[i].trim();
        i++;
      }
      let html = ord ? "<ol>" : "<ul>", sub = false;
      for (const it of items) {
        if (it.niv && !sub) { html += "<ul>"; sub = true; }
        if (!it.niv && sub) { html += "</ul>"; sub = false; }
        html += `<li>${inline(it.t)}</li>`;
      }
      out.push(html + (sub ? "</ul>" : "") + (ord ? "</ol>" : "</ul>"));
      continue;
    }
    if (!l.trim()) { i++; continue; }
    const p = [];
    while (i < L.length && L[i].trim() && !/^\s*(```|#{1,4}\s|>|[-*+]\s|\d+[.)]\s)/.test(L[i]) && !/^\s*\|.*\|\s*$/.test(L[i])) p.push(L[i++]);
    if (!p.length) p.push(L[i++]);
    out.push(`<p>${p.map(inline).join("<br>")}</p>`);
  }
  return out.join("");
}

// ---- Estructura
function iniciar() {
  const st = document.createElement("style"); st.textContent = CSS; document.head.appendChild(st);
  const raiz = document.createElement("div");
  raiz.id = "rbc";
  raiz.innerHTML = `
    <button class="rbc-fab" type="button" aria-label="Abrir el asistente">${ICO.chat}<span>Asistente</span></button>
    <section class="rbc-panel" role="dialog" aria-label="Asistente RubriBetter">
      <header class="rbc-cab">
        <div class="rbc-logo">RB</div>
        <div class="rbc-tit"><b>Asistente RubriBetter</b><small class="rbc-modelo">Cargando…</small></div>
        <button class="rbc-ico rbc-nueva" type="button" title="Nueva conversación">${ICO.nueva}</button>
        <button class="rbc-ico rbc-agrandar" type="button" title="Agrandar">${ICO.grande}</button>
        <button class="rbc-ico rbc-cerrar" type="button" title="Cerrar (Esc)">${ICO.cerrar}</button>
      </header>
      <div class="rbc-msgs"></div>
      <div class="rbc-pie">
        <div class="rbc-caja">
          <textarea class="rbc-in" rows="1" placeholder="Pregunta sobre el proyecto o pide ayuda…"></textarea>
          <button class="rbc-env" type="button" title="Enviar (Enter)">${ICO.enviar}</button>
        </div>
        <div class="rbc-nota">Enter envía · Shift+Enter nueva línea</div>
      </div>
    </section>`;
  document.body.appendChild(raiz);
  const $ = s => raiz.querySelector(s);
  const msgs = $(".rbc-msgs"), entrada = $(".rbc-in"), btnEnv = $(".rbc-env");
  let historial = lee(K.hist, []), control = null, infoCargada = false;

  if (PAGINA) raiz.classList.add("pagina", "abierto");

  function abrir(si) {
    if (PAGINA) return;
    raiz.classList.toggle("abierto", si); guarda(K.abierto, si);
    if (si) { cargarInfo(); alFinal(); setTimeout(() => entrada.focus(), 50); }
  }
  function agrandar(si) {
    raiz.classList.toggle("grande", si); guarda(K.grande, si);
    $(".rbc-agrandar").innerHTML = si ? ICO.chico : ICO.grande;
    $(".rbc-agrandar").title = si ? "Achicar" : "Agrandar";
  }
  function cargarInfo() {
    if (infoCargada) return; infoCargada = true;
    fetch(BASE + "/api/chatbot/info").then(r => r.json()).then(i => {
      const m = $(".rbc-modelo");
      const demo = i.modelo === "demo-local";
      m.textContent = (demo ? "demo-local (sin IA_API_KEY)" : i.modelo) + (i.archivo ? ` · ${i.archivo.split("/").pop()}` : " · sin contexto");
      m.classList.toggle("demo", demo);
      m.title = i.archivo ? `Contexto: ${i.archivo} (~${i.tokens_aprox} tokens)` : "No se encontró Contexto/Chatbox_context.md";
    }).catch(() => { infoCargada = false; $(".rbc-modelo").textContent = "Sin conexión con el asistente"; });
  }
  const alFinal = () => { msgs.scrollTop = msgs.scrollHeight; };
  const cerca = () => msgs.scrollHeight - msgs.scrollTop - msgs.clientHeight < 90;
  const guardarHist = () => guarda(K.hist, historial.slice(-60));

  function copiar(texto, b) {
    const ok = () => { const t = b.textContent; b.textContent = "Copiado"; setTimeout(() => b.textContent = t, 1200); };
    if (navigator.clipboard) navigator.clipboard.writeText(texto).then(ok).catch(() => {});
  }
  function burbuja(rol, contenido, meta) {
    const d = document.createElement("div");
    d.className = "rbc-m " + (rol === "user" ? "yo" : "bot");
    d.innerHTML = '<div class="rbc-txt"></div><div class="rbc-meta"></div>';
    const t = d.querySelector(".rbc-txt");
    if (rol === "user") t.textContent = contenido; else t.innerHTML = contenido ? md(contenido) : "";
    if (rol !== "user" && contenido) pie(d, contenido, meta);
    msgs.appendChild(d);
    return d;
  }
  function pie(d, contenido, meta) {
    const p = d.querySelector(".rbc-meta"); p.innerHTML = "";
    const b = document.createElement("button"); b.className = "rbc-mini"; b.type = "button"; b.textContent = "Copiar";
    b.onclick = () => copiar(contenido, b); p.appendChild(b);
    if (meta) { const s = document.createElement("span"); s.textContent = meta; p.appendChild(s); }
  }
  msgs.addEventListener("click", e => {
    const b = e.target.closest(".rbc-copiar-cod");
    if (b) copiar(b.parentElement.querySelector("code").textContent, b);
  });
  function pintar() {
    msgs.innerHTML = "";
    if (!historial.length) {
      const ini = document.createElement("div");
      ini.className = "rbc-inicio";
      ini.innerHTML = `<h3>Hola, ¿en qué te ayudo?</h3><p>Conozco el proyecto Rúbricas con IA: cómo se usa, funcionalidades,
        IA, base de datos, API, avances y pitch. También te ayudo con tareas generales.</p><div class="rbc-sug"></div>`;
      for (const [t, q] of SUGERENCIAS) {
        const b = document.createElement("button"); b.type = "button";
        b.innerHTML = `<b>${esc(t)}</b>${esc(q)}`;
        b.onclick = () => enviar(q);
        ini.querySelector(".rbc-sug").appendChild(b);
      }
      msgs.appendChild(ini);
      return;
    }
    for (const m of historial) burbuja(m.role, m.content, m.meta);
    alFinal();
  }
  function ocupado(si) {
    btnEnv.innerHTML = si ? ICO.parar : ICO.enviar;
    btnEnv.title = si ? "Detener" : "Enviar (Enter)";
  }
  function ajustar() { entrada.style.height = "auto"; entrada.style.height = Math.min(entrada.scrollHeight, 140) + "px"; }

  async function enviar(texto) {
    texto = (texto ?? entrada.value).trim();
    if (!texto || control) return;
    entrada.value = ""; ajustar();
    if (!historial.length) msgs.innerHTML = "";
    historial.push({ role: "user", content: texto }); guardarHist();
    burbuja("user", texto);
    const d = burbuja("assistant", ""), t = d.querySelector(".rbc-txt");
    t.innerHTML = '<span class="rbc-puntos"><span></span><span></span><span></span></span>';
    alFinal();
    control = new AbortController(); ocupado(true);
    let resp = "", meta = "", error = "";
    try {
      const r = await fetch(BASE + "/api/chatbot/chat", { method: "POST", headers: { "Content-Type": "application/json" },
        signal: control.signal, body: JSON.stringify({ mensajes: historial.map(({ role, content }) => ({ role, content })) }) });
      if (!r.ok) throw new Error(r.status === 404 ? "El asistente no está activo en este servidor (reinicia la app)." : "El servidor respondió " + r.status);
      const lector = r.body.getReader(), dec = new TextDecoder();
      let buf = "";
      for (;;) {
        const { value, done } = await lector.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        let k;
        while ((k = buf.indexOf("\n")) >= 0) {
          const linea = buf.slice(0, k).trim(); buf = buf.slice(k + 1);
          if (!linea) continue;
          const ev = JSON.parse(linea);
          if (ev.t === "delta") {
            const seguir = cerca();
            resp += ev.x; t.innerHTML = md(resp); t.classList.add("rbc-cursor");
            if (seguir) alFinal();
          } else if (ev.t === "fin") meta = `${ev.modelo} · ${ev.segundos} s`;
          else if (ev.t === "error") error = ev.x;
        }
      }
    } catch (e) {
      if (e.name === "AbortError") meta = "detenido"; else error = e.message;
    }
    t.classList.remove("rbc-cursor");
    if (resp) {
      t.innerHTML = md(resp);
      historial.push({ role: "assistant", content: resp, meta }); guardarHist();
      pie(d, resp, meta);
    } else if (!error) {
      d.remove();                        // detenido antes de responder: queda la pregunta
    }
    if (error) {
      if (!resp) { t.remove(); historial.pop(); guardarHist(); }
      const e = document.createElement("div"); e.className = "rbc-error"; e.textContent = "Error: " + error;
      d.prepend(e);
    }
    control = null; ocupado(false); entrada.focus();
  }

  $(".rbc-fab").onclick = () => abrir(true);
  $(".rbc-cerrar").onclick = () => abrir(false);
  $(".rbc-agrandar").onclick = () => agrandar(!raiz.classList.contains("grande"));
  $(".rbc-nueva").onclick = () => { if (control) control.abort(); historial = []; guardarHist(); pintar(); entrada.focus(); };
  btnEnv.onclick = () => control ? control.abort() : enviar();
  entrada.addEventListener("input", ajustar);
  entrada.addEventListener("keydown", e => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); enviar(); }
  });
  document.addEventListener("keydown", e => {
    if (e.key === "Escape" && raiz.classList.contains("abierto") && !PAGINA && raiz.contains(document.activeElement)) abrir(false);
  });

  pintar();
  agrandar(lee(K.grande, false));
  if (PAGINA) { cargarInfo(); entrada.focus(); } else if (lee(K.abierto, false)) abrir(true);
}

if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", iniciar); else iniciar();
})();
"""


# ---- Modo independiente (sin la app)
app = FastAPI(title="Asistente RubriBetter", version="2.0")
app.include_router(router)
app.add_api_route("/", pagina, response_class=HTMLResponse, include_in_schema=False)


if __name__ == "__main__":
    import uvicorn

    nombre, _ = contexto()
    print(f"→ Asistente RubriBetter en http://localhost:{PUERTO}   (Ctrl+C para detener)")
    print(f"→ IA: {modelo()} · contexto: {nombre or 'NO ENCONTRADO (Contexto/Chatbox_context.md)'}")
    print("→ Dentro de la app (python app/main.py) aparece como el botón flotante «Asistente».")
    threading.Timer(1.5, lambda: webbrowser.open(f"http://localhost:{PUERTO}")).start()
    uvicorn.run(app, host="127.0.0.1", port=PUERTO, log_level="warning")
