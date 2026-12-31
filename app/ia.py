# IA (API tipo OpenAI o demo-local): genera rúbricas y califica trabajos con el documento completo
import contextvars
import hashlib
import json
import os
import re
import time
import unicodedata
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
from pypdf import PdfReader

NIVELES = [  # nombre, proporción del puntaje del criterio, prefijo del descriptor
    ("Excelente", 1.0, "Cumple plenamente"),
    ("Satisfactorio", 0.75, "Cumple con observaciones menores"),
    ("En proceso", 0.5, "Cumple parcialmente"),
    ("Insuficiente", 0.0, "No cumple"),
]
MAX_DIRECTO = int(os.getenv("IA_MAX_TEXTO_DIRECTO", "40000"))   # hasta aquí el texto va completo en un solo pedido
TROZO = int(os.getenv("IA_TROZO_TEXTO", "40000"))               # si es más largo: partes de este tamaño
POR_LOTE = int(os.getenv("IA_IMAGENES_POR_LOTE", "6"))          # imágenes por pedido
PARALELO = int(os.getenv("IA_PARALELO", "3"))                   # pedidos simultáneos a la API
SALIDA_CALIFICAR = int(os.getenv("IA_MAX_SALIDA", "5000"))     # tokens de respuesta al calificar (que no se corte el JSON)
CACHE = Path(__file__).resolve().parents[1] / "uploads" / "cache"


def modelo_activo() -> str:
    return os.getenv("IA_MODEL", "free/gpt-6-luna") if os.getenv("IA_API_KEY") else "demo-local"


# ---- Lectura rápida (al subir archivos)
# Texto plano de un PDF o Word (.docx) y número de páginas (solo PDF); se guarda en la BD al subir
def extraer_texto(ruta: Path) -> tuple[str, int | None]:
    ext = ruta.suffix.lower()
    if ext == ".pdf":
        pdf = PdfReader(str(ruta))
        return "\n".join((p.extract_text() or "") for p in pdf.pages).strip(), len(pdf.pages)
    if ext == ".docx":
        with zipfile.ZipFile(ruta) as z:
            xml = z.read("word/document.xml").decode("utf-8", "ignore")
        parrafos = [re.sub(r"<[^>]+>", "", p) for p in re.findall(r"<w:p[ >].*?</w:p>", xml, re.S)]
        return "\n".join(p for p in parrafos if p.strip()).strip(), None
    raise ValueError("Formato no soportado: sube un PDF o un Word (.docx).")


def _norm(s: str) -> str:
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()


# ---- Cliente del modelo: cadena de proveedores
# Principal (IA_*) y respaldos IA_2_*, IA_3_*, IA_4_* (.env). Si uno falla (caído, sin cupo diario, no acepta imágenes
# o el pedido es muy grande para él) el MISMO pedido —con todo lo ya analizado— pasa al siguiente, sin detenerse.
PREFERIDOS = {   # si un respaldo no trae IA_n_MODEL, se elige solo de su lista de modelos
    "generativelanguage": [r"gemini-[\d.]+-flash$", r"gemini-flash-latest", r"gemini-.*flash"],
    "groq": [r"llama-4-(scout|maverick)", r"gpt-oss-120b", r"llama-3\.3-70b"],
    "openrouter": [r"openrouter/free$", r"gemini.*:free$", r"gemma.*:free$", r"llama-4.*:free$", r":free$"],
}
_MODELOS: dict[str, str] = {}
AVISO_MODELO = contextvars.ContextVar("aviso_modelo", default=None)   # avisa a la pantalla en vivo qué modelo responde
_ULTIMO = contextvars.ContextVar("ultimo_modelo", default=None)
CANCELAR = contextvars.ContextVar("cancelar", default=None)          # threading.Event: el docente canceló la calificación
LIMITE = contextvars.ContextVar("limite_tiempo", default=None)        # hora tope de la calificación (exigencia alta)
PRESUPUESTO_ALTO = int(os.getenv("IA_PRESUPUESTO_ALTO", "540"))       # 9 min: la revisión minuciosa entra si sobra tiempo
NOMBRES = {"apinex": "apinex", "generativelanguage": "Gemini", "groq": "Groq", "openrouter": "OpenRouter",
           "deepseek": "DeepSeek", "cerebras": "Cerebras", "mistral": "Mistral"}


def _nombre(p: dict) -> str:
    return next((v for k, v in NOMBRES.items() if k in p["base"]), p["nombre"])


def _anunciar(p: dict, modelo: str, fallas: list[str]) -> None:
    aviso, actual = AVISO_MODELO.get(), f"{_nombre(p)} · {modelo}"
    if not aviso:
        return
    holder = _ULTIMO.get()
    if holder is None:
        holder = {}
        _ULTIMO.set(holder)
    if holder.get("v") == actual and not fallas:
        return
    holder["v"] = actual
    try:
        aviso({"tipo": "modelo", "modelo": actual, "motivo": "; ".join(fallas)[:240]})
    except Exception:
        pass
_PAUSAS: dict[str, float] = {}       # proveedor → hasta cuándo no se usa (sin cupo)


class _Falla(Exception):
    pass


def proveedores() -> list[dict]:
    lista = []
    for pre in ["IA_", "IA_2_", "IA_3_", "IA_4_"]:
        if not os.getenv(pre + "API_KEY"):
            continue
        base = os.getenv(pre + "BASE_URL", "https://api.apinex.bond/v1" if pre == "IA_" else "").rstrip("/")
        if base:
            lista.append({"nombre": pre.rstrip("_"), "base": base, "clave": os.getenv(pre + "API_KEY"),
                          "modelo": os.getenv(pre + "MODEL", "free/gpt-6-luna" if pre == "IA_" else "")})
    return lista


def _modelo(p: dict) -> str:
    if p["modelo"]:
        return p["modelo"]
    if p["base"] in _MODELOS:
        return _MODELOS[p["base"]]
    r = httpx.get(p["base"] + "/models", headers={"Authorization": f"Bearer {p['clave']}"}, timeout=30)
    r.raise_for_status()
    ids = [m.get("id", "").removeprefix("models/") for m in r.json().get("data", [])]
    for clave, patrones in PREFERIDOS.items():
        if clave in p["base"]:
            for pat in patrones:
                hallados = sorted((i for i in ids if re.search(pat, i)), reverse=True)
                if hallados:
                    _MODELOS[p["base"]] = hallados[0]
                    return hallados[0]
    if not ids:
        raise _Falla("no tiene modelos disponibles")
    _MODELOS[p["base"]] = ids[0]
    return ids[0]


def _pedir(p: dict, sistema: str, usuario, espera: int, max_tokens: int | None) -> str:
    cuerpo = {"model": _modelo(p), "temperature": 0.2,
              "messages": [{"role": "system", "content": sistema}, {"role": "user", "content": usuario}],
              "response_format": {"type": "json_object"}}
    if max_tokens:
        cuerpo["max_tokens"] = max_tokens
    cab = {"Authorization": f"Bearer {p['clave']}"}
    url = p["base"] + "/chat/completions"
    servidor = 0
    for _ in range(8):
        try:
            r = httpx.post(url, headers=cab, json=cuerpo, timeout=espera)
        except httpx.TimeoutException:            # se demoró demasiado: no se espera otra vez, pasa al siguiente
            _PAUSAS[p["base"]] = time.time() + 120
            raise _Falla(f"tardó más de {espera} s")
        except httpx.TransportError as e:          # sin conexión: un reintento y al siguiente
            servidor += 1
            if servidor <= 1:
                time.sleep(5)
                continue
            raise _Falla(f"sin conexión ({type(e).__name__})")
        txt = r.text[:600]
        if r.status_code in (400, 422) and "max_tokens" in cuerpo and "token" in txt.lower():
            cuerpo.pop("max_tokens", None)          # no acepta ese máximo de salida
            continue
        if r.status_code in (400, 422) and "response_format" in cuerpo and re.search(r"response_format|json|temperature", txt, re.I):
            cuerpo.pop("response_format", None)     # sin modo JSON / sin temperatura
            cuerpo.pop("temperature", None)
            continue
        if r.status_code == 429:
            diario = re.search(r"day|daily|quota|per.?day|RPD|exhaust|credits", txt, re.I)
            _PAUSAS[p["base"]] = time.time() + (6 * 3600 if diario else 90)   # sin cupo: se salta un rato
            raise _Falla("sin cupo" + (" diario" if diario else " por minuto"))
        if r.status_code in (500, 502, 503, 504, 520, 522, 524, 529):
            servidor += 1
            if servidor <= 2:
                time.sleep(15 * servidor)           # caída momentánea: 15 s y 30 s, luego al siguiente proveedor
                continue
            _PAUSAS[p["base"]] = time.time() + 120      # caído: 2 min sin esperarlo, pasan directo al siguiente
            raise _Falla(f"servidor caído (error {r.status_code})")
        if r.status_code in (401, 402, 403):
            _PAUSAS[p["base"]] = time.time() + 6 * 3600
            raise _Falla(f"clave sin acceso o sin créditos (error {r.status_code})")
        if r.status_code in (404, 413) or (r.status_code in (400, 422) and isinstance(usuario, list)):
            raise _Falla(f"no puede con este pedido (error {r.status_code}: {re.sub(r'<[^>]+>', '', txt)[:150]})")
        if r.status_code >= 400:
            raise _Falla(f"error {r.status_code}: {re.sub(r'<[^>]+>', '', txt)[:200]}")
        try:
            return r.json()["choices"][0]["message"]["content"] or ""
        except (ValueError, KeyError, IndexError, TypeError):
            raise _Falla("respuesta inesperada") from None
    raise _Falla("no aceptó el pedido")


# Pedido a la IA (usuario: texto o lista de partes con imágenes): prueba cada proveedor de la cadena en orden
def _chat(sistema: str, usuario: str | list, espera: int | None = None, max_tokens: int | None = None) -> str:
    if CANCELAR.get() is not None and CANCELAR.get().is_set():
        raise RuntimeError("Calificación cancelada por el docente")
    espera = espera or int(os.getenv("IA_ESPERA", "180"))
    if LIMITE.get():                 # con presupuesto de tiempo, ningún pedido se pasa de la hora tope
        espera = int(max(45, min(espera, LIMITE.get() - time.time())))
    cadena = proveedores()
    activos = [p for p in cadena if _PAUSAS.get(p["base"], 0) < time.time()] or cadena   # si todos pausados, se reintenta igual
    fallas = []
    for p in activos:
        try:
            res = _pedir(p, sistema, usuario, espera, max_tokens)
            _anunciar(p, _modelo(p), fallas)
            return res
        except _Falla as e:
            fallas.append(f"{_nombre(p)}: {e}")
        except httpx.HTTPError as e:
            fallas.append(f"{_nombre(p)}: {type(e).__name__}")
    raise RuntimeError("Ningún proveedor de IA pudo responder (" + "; ".join(fallas) + "). Lo analizado quedó guardado: "
                       "vuelve a intentar en unos minutos")


# Cierra un JSON cortado (respuesta que se quedó sin tokens): conserva lo completo y cierra llaves/corchetes
def _reparar_json(texto: str) -> str:
    pila, en_cadena, escape, corte = [], False, False, None
    for i, ch in enumerate(texto):
        if en_cadena:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                en_cadena = False
            continue
        if ch == '"':
            en_cadena = True
        elif ch in "{[":
            pila.append(ch)
        elif ch in "}]":
            if not pila:
                break
            pila.pop()
            corte = (i + 1, list(pila))
            if not pila:
                return texto[:i + 1]
        elif ch == ",":
            corte = (i, list(pila))
    if not corte:
        raise ValueError("la respuesta no contiene un objeto JSON completo")
    fin, abiertos = corte
    return texto[:fin].rstrip().rstrip(",") + "".join("}" if a == "{" else "]" for a in reversed(abiertos))


def _json(texto: str) -> dict:
    texto = re.sub(r"<think>.*?</think>", "", texto, flags=re.S)       # modelos con razonamiento visible
    texto = re.sub(r"```(?:json)?", "", texto)                          # bloque de código markdown
    ini, fin = texto.find("{"), texto.rfind("}")
    if ini < 0:
        raise ValueError("la respuesta no contiene un objeto JSON")
    try:
        if fin <= ini:
            raise ValueError
        return json.loads(texto[ini:fin + 1])
    except ValueError:
        try:
            return json.loads(_reparar_json(texto[ini:]))
        except ValueError:
            raise ValueError("el JSON está incompleto o mal formado (¿respuesta cortada?)") from None


# Llama al modelo y valida; si el JSON no sirve, reintenta explicando el error (intentos=2 por defecto)
# clave: guarda en disco la respuesta válida (si se interrumpe después, al retomar no se vuelve a pagar)
def _preguntar(sistema: str, usuario: str | list, validar, intentos: int = 2, clave: list[str] | None = None, **opciones):
    error = None
    archivo = _archivo_cache(clave) if clave else None
    guardada = None
    if archivo:
        try:
            guardada = json.loads(archivo.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    for _ in range(intentos):
        extra = f"\n\nTu respuesta anterior no fue válida ({error}). Responde SOLO el JSON corregido." if error else ""
        try:
            if isinstance(guardada, str):
                crudo, guardada = guardada, None
            else:
                msg = usuario + extra if isinstance(usuario, str) else usuario + ([{"type": "text", "text": extra}] if extra else [])
                crudo = _chat(sistema, msg, **opciones)
            res = validar(_json(crudo))
            if archivo:
                try:
                    CACHE.mkdir(parents=True, exist_ok=True)
                    archivo.write_text(json.dumps(crudo, ensure_ascii=False), encoding="utf-8")
                except OSError:
                    pass
            return res
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            error = str(e)
    corto = re.sub(r" \(nivel_id válidos:[^)]*\)|\. Puedes responder SOLO.*$", "", error or "")   # al usuario, sin la lista larga
    raise RuntimeError(f"La IA no devolvió un JSON válido tras {intentos} intentos: {corto[:300]}. Vuelve a intentar.")


# ---- Documentos largos: partes, lotes, paralelo, caché
SISTEMA_PARTE = {
    "guia": """Lees UNA PARTE de la guía de una actividad universitaria (texto y tablas). Extrae, sin inventar, todo lo que
sirva para diseñar la rúbrica: actividades o pasos, entregables, requisitos de contenido y de formato, puntajes o pesos,
criterios mencionados y restricciones. Sé concreto y breve, en viñetas.
Responde SOLO con JSON: {"contenido":"viñetas con lo extraído"}""",
    "trabajo": """Eres un docente universitario. Recibes la rúbrica, la lista de REQUISITOS DE LA GUÍA (si la hay) y UNA
PARTE del trabajo largo de un estudiante (texto y tablas). Anota SOLO lo que hay en esta parte, sin poner nota:
1) Cada requisito de la guía que aparece en esta parte: [req n] qué se hizo, dónde (página) y si está completo,
   incompleto (sin captura, sin resultado, superficial) o con errores. No anotes los que no aparecen.
2) Cada criterio con evidencia: [criterio_id=n] datos concretos (cifras, nombres, secciones, páginas), qué tan
   desarrollado está (explicación propia o solo capturas / una línea) y qué falta o está mal.
3) [errores] lo que no tiene sentido en esta parte, con su página: cifras que no cuadran entre texto y tablas,
   conceptos mal aplicados, conclusiones sin sustento, texto genérico sin relación con los datos; y si la ortografía
   o la redacción tienen muchos errores, dilo con 2 o 3 ejemplos.
Máximo 40 palabras por requisito, 80 por criterio y 100 en [errores].
Responde SOLO con JSON: {"contenido":"[req 1] ...  [criterio_id=1] ...  [errores] ..."}""",
}
SISTEMA_IMAGENES = """Recibes imágenes de un documento (capturas, gráficos, dashboards, diagramas, tablas o páginas escaneadas),
cada una precedida de su número. Describe cada una con precisión: qué muestra, los textos y cifras que se leen y FOCO.
No inventes lo que no se lee. Máximo 90 palabras por imagen.
Responde SOLO con JSON: {"imagenes":[{"n":1,"descripcion":"..."}]}"""
FOCO_IMAGENES = {"guia": "qué requisito o instrucción de la actividad aporta",
                 "trabajo": "qué evidencia aporta para los criterios de la rúbrica"}


def _archivo_cache(clave: list[str]) -> Path:
    return CACHE / (hashlib.sha256("\x1f".join([modelo_activo(), *clave]).encode()).hexdigest()[:40] + ".json")


# Guarda en disco el resultado de un pedido intermedio para no volver a pagarlo
def _cacheado(clave: list[str], fn):
    archivo = _archivo_cache(clave)
    try:
        return json.loads(archivo.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    res = fn()
    try:
        CACHE.mkdir(parents=True, exist_ok=True)
        archivo.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return res


# Manda un evento de progreso a la interfaz (calificación en vivo); nunca interrumpe el trabajo
def _avisar(progreso, **evento) -> None:
    if progreso:
        try:
            progreso(evento)
        except Exception:
            pass


# Envuelve un pedido intermedio para avisar cuándo empieza, cuándo termina y qué encontró
def _paso(progreso, id_: str, texto: str, clave: list[str], fn, resumen):
    def correr():
        cache = _archivo_cache(clave).exists()
        _avisar(progreso, tipo="paso", id=id_, texto=texto, estado="en_curso", cache=cache)
        try:
            res = fn()
        except Exception as e:
            _avisar(progreso, tipo="paso", id=id_, texto=texto, estado="error", detalle=str(e)[:300])
            raise
        _avisar(progreso, tipo="paso", id=id_, texto=texto, estado="listo", cache=cache, detalle=resumen(res))
        return res
    return correr


def _paralelo(tareas: list):
    if len(tareas) <= 1:
        return [t() for t in tareas]
    ctxs = [contextvars.copy_context() for _ in tareas]       # cada hilo conserva el aviso de modelo
    with ThreadPoolExecutor(max_workers=max(1, PARALELO)) as ex:
        return list(ex.map(lambda tc: tc[1].run(tc[0]), zip(tareas, ctxs)))


def _rango(etiquetas: list[str]) -> str:
    nums = [int(m.group(1)) for e in etiquetas if (m := re.search(r"(\d+)", e))]
    if not nums:
        return ""
    if etiquetas[0].startswith("Página"):
        return f"págs. {nums[0]}–{nums[-1]}" if nums[0] != nums[-1] else f"pág. {nums[0]}"
    return f"secciones {nums[0]}–{nums[-1]}" if nums[0] != nums[-1] else f"sección {nums[0]}"


# Agrupa páginas (o bloques de Word) en partes de hasta TROZO caracteres: [(texto, "págs. 1–12")]
def _partes(doc) -> list[tuple[str, str]]:
    salida, actual, etiquetas = [], "", []

    def cerrar():
        nonlocal actual, etiquetas
        if actual.strip():
            salida.append((actual, _rango(etiquetas)))
        actual, etiquetas = "", []
    for etiqueta, texto in doc.bloques:
        b = f"--- {etiqueta} ---\n{texto}\n"
        if actual and len(actual) + len(b) > TROZO:
            cerrar()
        while len(b) > TROZO:                       # una página gigante se parte
            salida.append((b[:TROZO], _rango([etiqueta])))
            b = b[TROZO:]
        actual += b
        etiquetas.append(etiqueta)
    cerrar()
    return salida


def _etiqueta(img: dict) -> str:
    return f"Imagen {img['n']}" + (f" (pág. {img['pagina']})" if img.get("pagina") else "")


def _clave_parte(tipo: str, foco: str, texto: str) -> list[str]:
    return [f"parte-{tipo}" + ("-v3" if tipo == "trabajo" else ""), foco, texto]   # v3: anota requisitos y errores


def _clave_lote(tipo: str, foco: str, lote: list[dict]) -> list[str]:
    return [f"imgs-{tipo}", foco, *(f"{i['n']}:{hashlib.md5(i['url'].encode()).hexdigest()}" for i in lote)]


def _resumir_parte(tipo: str, foco: str, i: int, total: int, texto: str) -> str:
    def validar(d: dict) -> str:
        r = str(d.get("contenido") or "").strip()
        if not r:
            raise ValueError("falta «contenido»")
        return r
    usuario = f"{foco}\n\n=== PARTE {i} DE {total} DEL DOCUMENTO ===\n{texto}".strip()
    return _cacheado(_clave_parte(tipo, foco, texto), lambda: _preguntar(SISTEMA_PARTE[tipo], usuario, validar))


def _describir_lote(tipo: str, foco: str, lote: list[dict]) -> dict:
    contenido = [{"type": "text", "text": f"{foco}\n\nDescribe estas {len(lote)} imágenes del documento.".strip()}]
    for img in lote:
        contenido += [{"type": "text", "text": _etiqueta(img) + ":"}, {"type": "image_url", "image_url": {"url": img["url"]}}]

    def validar(d: dict) -> dict:
        salida = {str(int(x["n"])): str(x.get("descripcion") or "").strip() for x in d["imagenes"]}
        if not salida:
            raise ValueError("no describiste ninguna imagen")
        return salida
    return _cacheado(_clave_lote(tipo, foco, lote),
                     lambda: _preguntar(SISTEMA_IMAGENES.replace("FOCO", FOCO_IMAGENES[tipo]), contenido, validar))


# Partes del mensaje con el documento completo: directo si cabe; si no, por partes (texto) y lotes (imágenes)
def _contexto(doc, tipo: str, foco: str = "", progreso=None, paso_final: str = "", previos=(), describir=False) -> tuple[list, dict]:
    texto, imgs = doc.texto, doc.imagenes
    partes = _partes(doc) if len(texto) > MAX_DIRECTO else []
    # describir=True: las imágenes se describen una vez (en lotes, en paralelo, en caché) y los pedidos grandes van solo
    # con texto; así la revisión y la calificación no vuelven a procesar las imágenes y caben en más proveedores
    lotes = [imgs[i:i + POR_LOTE] for i in range(0, len(imgs), POR_LOTE)] if len(imgs) > POR_LOTE or (describir and imgs) else []
    tareas = []
    for i, (p, rango) in enumerate(partes, 1):
        tareas.append(_paso(progreso, f"parte-{i}", f"Leyendo el texto: parte {i} de {len(partes)} ({rango})",
                            _clave_parte(tipo, foco, p), lambda i=i, p=p: _resumir_parte(tipo, foco, i, len(partes), p),
                            lambda r: r[:400]))
    for k, lote in enumerate(lotes, 1):
        pags = sorted({i["pagina"] for i in lote if i.get("pagina")})
        donde = f", págs. {pags[0]}–{pags[-1]}" if len(pags) > 1 else f", pág. {pags[0]}" if pags else ""
        tareas.append(_paso(progreso, f"lote-{k}",
                            f"Mirando imágenes: lote {k} de {len(lotes)} (imágenes {lote[0]['n']}–{lote[-1]['n']}{donde})",
                            _clave_lote(tipo, foco, lote), lambda lote=lote: _describir_lote(tipo, foco, lote),
                            lambda r: "\n".join(f"Imagen {n}: {d[:160]}" for n, d in r.items())))
    for i, (_, rango) in enumerate(partes, 1):
        _avisar(progreso, tipo="paso", id=f"parte-{i}", texto=f"Leyendo el texto: parte {i} de {len(partes)} ({rango})", estado="pendiente")
    for k, lote in enumerate(lotes, 1):
        _avisar(progreso, tipo="paso", id=f"lote-{k}", texto=f"Mirando imágenes: lote {k} de {len(lotes)}", estado="pendiente")
    for id_, txt in previos:
        _avisar(progreso, tipo="paso", id=id_, texto=txt, estado="pendiente")
    if paso_final:
        _avisar(progreso, tipo="paso", id="final", texto=paso_final, estado="pendiente")
    resultados = _paralelo(tareas)
    info = {"paginas": doc.paginas, "caracteres": len(texto), "imagenes": len(imgs), "omitidas": doc.omitidas,
            "partes": len(partes) or 1, "lotes": len(lotes) or (1 if imgs else 0), "llamadas": len(tareas) + 1}
    nombre = "GUÍA DE LA ACTIVIDAD" if tipo == "guia" else "TRABAJO DEL ESTUDIANTE"
    if partes:
        cuerpo = (f"=== {nombre}: documento largo{f' ({doc.paginas} páginas)' if doc.paginas else ''}, analizado COMPLETO "
                  f"en {len(partes)} partes. Lo extraído de cada parte ===\n" +
                  "\n\n".join(f"[Parte {i} de {len(partes)}, {partes[i - 1][1]}]\n{r}"
                              for i, r in enumerate(resultados[:len(partes)], 1)))
    else:
        cuerpo = (f"=== {nombre} (completo{f', {doc.paginas} páginas' if doc.paginas else ''}; las tablas van como filas "
                  f"«a | b» y las imágenes se marcan como [Imagen n]) ===\n{texto or '(sin texto extraíble: usa las imágenes)'}")
    contenido = [{"type": "text", "text": cuerpo}]
    if lotes:
        desc = {k: v for r in resultados[len(partes):] for k, v in r.items()}
        contenido.append({"type": "text", "text": f"=== IMÁGENES DEL DOCUMENTO ({len(imgs)}, descritas por lotes) ===\n" +
                          "\n".join(f"{_etiqueta(i)}: {desc.get(str(i['n']), '(sin descripción)')}" for i in imgs)})
    elif imgs:
        contenido.append({"type": "text", "text": f"=== IMÁGENES DEL DOCUMENTO ({len(imgs)}): solo las zonas con imágenes o "
                                                  f"gráficos; en el texto aparecen como [Imagen n] ==="})
        for i in imgs:
            contenido += [{"type": "text", "text": _etiqueta(i) + ":"}, {"type": "image_url", "image_url": {"url": i["url"]}}]
    return contenido, info


# Une la cabecera con el documento; sin imágenes va como texto simple (sirve con cualquier proveedor)
def _mensaje(cabecera: str, contenido: list) -> str | list:
    partes = [{"type": "text", "text": cabecera}] + contenido
    if any(p["type"] == "image_url" for p in partes):
        return partes
    return "\n\n".join(p["text"] for p in partes)


def resumen_analisis(info: dict) -> str:
    if not info:
        return ""
    t = [f"{info['paginas']} pág." if info.get("paginas") else f"{info.get('caracteres', 0):,} caracteres".replace(",", " ")]
    if info.get("imagenes"):
        t.append(f"{info['imagenes']} imagen(es)" + (f" en {info['lotes']} lote(s)" if info.get("lotes", 0) > 1 else ""))
    if info.get("omitidas"):
        t.append(f"{info['omitidas']} repetida(s) omitida(s)")
    if info.get("partes", 1) > 1:
        t.append(f"texto en {info['partes']} partes")
    t.append(f"{info.get('llamadas', 1)} llamada(s) a la IA")
    return ", ".join(t)


def _aviso_imagenes(e: Exception) -> RuntimeError:
    return RuntimeError(f"{e}. Si el error habla de imágenes o del formato del mensaje, el modelo {os.getenv('IA_MODEL')} "
                        "probablemente no acepta imágenes: usa en IA_MODEL (.env) un modelo con visión.")


# ---- Rúbrica
# Valida la estructura, deja los 4 niveles estándar en cada criterio y ajusta los pesos a 100
def normalizar_rubrica(data: dict) -> list[dict]:
    crits = data["criterios"]
    if not isinstance(crits, list) or not 1 <= len(crits) <= 10:
        raise ValueError("se esperan entre 1 y 10 criterios")
    salida = []
    for c in crits:
        niveles = c.get("niveles") or []
        if not 2 <= len(niveles) <= 6:
            raise ValueError(f"el criterio «{c.get('nombre')}» debe tener entre 2 y 6 niveles")
        desc = str(c.get("descripcion") or "").strip()[:600]
        dados = [(min(max(float(n["proporcion"]), 0), 1), str(n.get("descriptor") or "").strip()) for n in niveles]
        estandar = []
        for nombre, p, prefijo in NIVELES:   # toma el descriptor del nivel propuesto más cercano en proporción
            cerca = min(dados, key=lambda d: abs(d[0] - p))
            texto = cerca[1] if abs(cerca[0] - p) <= 0.13 and cerca[1] else f"{prefijo}: {desc[:1].lower() + desc[1:]}".rstrip(": ")
            estandar.append({"nombre": nombre, "proporcion": p, "descriptor": texto})
        salida.append({"nombre": str(c["nombre"]).strip()[:180] or "Criterio", "descripcion": desc,
                       "peso": max(float(c.get("peso") or 0), 0.01), "niveles": estandar})
    for c, p in zip(salida, pesos_de_5([c["peso"] for c in salida])):
        c["peso"] = p
    return salida


# Reparte 100 % en múltiplos de 5 (mínimo 5 por criterio) respetando las proporciones (mayor resto)
def pesos_de_5(pesos: list[float]) -> list[int]:
    total = sum(pesos) or 1
    ideal = [p * 20 / total for p in pesos]            # 20 bloques de 5 %
    base = [max(1, int(u)) for u in ideal]
    while sum(base) > 20:                              # sobran bloques: se quitan donde más se excedió
        i = max((i for i in range(len(base)) if base[i] > 1), key=lambda i: base[i] - ideal[i])
        base[i] -= 1
    while sum(base) < 20:                              # faltan bloques: van a los de mayor resto
        i = max(range(len(base)), key=lambda i: ideal[i] - base[i])
        base[i] += 1
    return [b * 5 for b in base]


SISTEMA_RUBRICA = """Eres un experto en evaluación universitaria. Lees la guía de una actividad y diseñas una rúbrica
analítica en español, clara y medible. Reglas:
- Criterios que evalúen lo que la guía realmente pide (actividades, entregables, requisitos de formato).
- Pesos en porcentaje, SIEMPRE múltiplos de 5 (5, 10, 15, 20, 25…), que sumen exactamente 100.
  Criterios de contenido con más peso que los de forma.
- Para cada criterio, 4 niveles: Excelente (proporcion 1), Satisfactorio (0.75), En proceso (0.5), Insuficiente (0),
  con descriptores observables y específicos de la actividad (no genéricos).
Responde SOLO con JSON con esta forma:
{"criterios":[{"nombre":"...","descripcion":"...","peso":30,
  "niveles":[{"nombre":"Excelente","proporcion":1,"descriptor":"..."}, ...]}]}"""

SISTEMA_RUBRICA_IMAGENES = SISTEMA_RUBRICA.replace(
    "Lees la guía de una actividad",
    "Lees la guía de una actividad (su texto y tablas completos, y sus imágenes o la descripción de ellas)",
).replace(
    'Responde SOLO con JSON con esta forma:\n{"criterios"',
    "Usa también lo que se ve en las imágenes (capturas, gráficos, tablas, diagramas) para los criterios.\n"
    "Responde SOLO con JSON con esta forma (en \"imagenes_vistas\" describe en 1-3 frases qué viste en las imágenes):\n"
    '{"imagenes_vistas":"...","criterios"',
)


# Devuelve (criterios, modelo, lo que la IA vio en las imágenes (solo modo imágenes), info del análisis)
def generar_rubrica(doc, titulo: str, instrucciones: str, n_criterios: int,
                    con_imagenes: bool = False) -> tuple[list[dict], str, str | None, dict]:
    if not os.getenv("IA_API_KEY"):
        vistas = "Modo demo-local: sin API de IA no se pueden analizar imágenes (se usó solo el texto)." if con_imagenes else None
        return _rubrica_local(doc.texto, titulo, n_criterios), "demo-local", vistas, {}
    cabecera = (f"Actividad: {titulo}\nNúmero de criterios deseado: {n_criterios}\n"
                f"Indicaciones del docente: {instrucciones or '(ninguna)'}")
    vistas = {}

    def validar(data: dict) -> list[dict]:
        vistas["texto"] = str(data.get("imagenes_vistas") or "").strip()
        return normalizar_rubrica(data)
    try:
        contenido, info = _contexto(doc, "guia")
        crits = _preguntar(SISTEMA_RUBRICA_IMAGENES if con_imagenes else SISTEMA_RUBRICA, _mensaje(cabecera, contenido), validar)
    except RuntimeError as e:
        if con_imagenes and doc.imagenes and "no puede con este pedido" in str(e) and len(proveedores()) == 1:
            raise _aviso_imagenes(e) from e
        raise
    if not con_imagenes:
        return crits, modelo_activo(), None, info
    vio = vistas.get("texto") or ("(la IA no describió las imágenes)" if doc.imagenes else "La guía no tiene imágenes ni gráficos.")
    return crits, modelo_activo(), f"{vio} [Analizado: {resumen_analisis(info)}]", info


# ---- Un solo criterio
SISTEMA_CRITERIO = """Eres un experto en evaluación universitaria. Rehaces UN SOLO criterio de una rúbrica en español,
según la guía de la actividad y lo que pide el docente. Si el docente no pide cambiar el enfoque, conserva la intención
del criterio y mejora su redacción y descriptores. No repitas lo que ya evalúan los otros criterios.
4 niveles: Excelente (proporcion 1), Satisfactorio (0.75), En proceso (0.5), Insuficiente (0), con descriptores
observables y específicos de la actividad.
Responde SOLO con JSON con esta forma:
{"nombre":"...","descripcion":"...","niveles":[{"nombre":"Excelente","proporcion":1,"descriptor":"..."}, ...]}"""


def pedido_criterio(titulo: str, criterio: dict, otros: list[str], indicacion: str) -> str:
    actual = "\n".join(f"  - {n['nombre']}: {n['descriptor']}" for n in criterio["niveles"])
    return (f"Actividad: {titulo}\n"
            f"Criterio a rehacer: «{criterio['nombre']}» ({float(criterio['peso']):g} % de la nota)\n"
            f"Descripción actual: {criterio.get('descripcion') or '(sin descripción)'}\nNiveles actuales:\n{actual}\n"
            f"Otros criterios de la rúbrica (no los repitas): {', '.join(otros) or '(ninguno)'}\n"
            f"Lo que pide el docente: {indicacion or 'mejóralo y hazlo más específico a la guía'}")


# Normaliza la respuesta a un criterio con los 4 niveles estándar, conservando su peso
def validar_criterio(peso: float):
    def validar(data: dict) -> dict:
        uno = normalizar_rubrica({"criterios": [{**data, "peso": peso}]})[0]
        uno["peso"] = peso
        return uno
    return validar


# Rehace un criterio con la guía completa (las partes y lotes ya analizados salen de la caché)
def regenerar_criterio(doc, titulo: str, criterio: dict, otros: list[str], indicacion: str,
                       con_imagenes: bool = False) -> tuple[dict, str]:
    if not os.getenv("IA_API_KEY"):
        desc = criterio.get("descripcion") or criterio["nombre"]
        return validar_criterio(criterio["peso"])({"nombre": criterio["nombre"], "descripcion": desc, "niveles": [
            {"nombre": nom, "proporcion": p, "descriptor": f"{pre}: {desc[:1].lower() + desc[1:]}"} for nom, p, pre in NIVELES]}), "demo-local"
    try:
        contenido, _ = _contexto(doc, "guia")
        nuevo = _preguntar(SISTEMA_CRITERIO, _mensaje(pedido_criterio(titulo, criterio, otros, indicacion), contenido),
                           validar_criterio(criterio["peso"]))
    except RuntimeError as e:
        if con_imagenes and doc.imagenes and "no puede con este pedido" in str(e) and len(proveedores()) == 1:
            raise _aviso_imagenes(e) from e
        raise
    return nuevo, modelo_activo()


SECCIONES = ["introduccion", "objetivo", "desarrollo", "resultado", "conclusion", "referencia"]


# Sin IA: las actividades numeradas de la guía pasan a ser criterios de contenido
def _rubrica_local(texto: str, titulo: str, n: int) -> list[dict]:
    plano = re.sub(r"\s+", " ", texto)
    acts = [m.group(1).strip(" ;:,")[:90] for m in re.finditer(
        r"(?<!\S)(?:\d{1,2}[.)]|(?:actividad|parte|pregunta|paso)\s*\d+[:.)-]?)\s+([^.?!]{8,120})", plano, re.I)]
    contenido = list(dict.fromkeys(acts))[: max(n - 2, 1)] or [f"Dominio del tema: {titulo}"[:90]]
    crits = [{"nombre": a[:1].upper() + a[1:], "descripcion": f"Desarrolla y evidencia: {a[:1].lower() + a[1:]}",
              "peso": 60 / len(contenido)} for a in contenido]
    t = _norm(texto)
    secciones = [s for s in SECCIONES if s in t]
    crits.append({"nombre": "Estructura y redacción del informe",
                  "descripcion": ("Incluye las secciones " + ", ".join(secciones) + "; redacción clara y ordenada")
                  if len(secciones) >= 3 else "Organización, claridad y ortografía del documento", "peso": 25})
    if re.search(r"referenc|bibliograf|ieee|apa|cita", t):
        estilo = "IEEE" if "ieee" in t else "APA" if "apa" in t else "solicitado"
        crits.append({"nombre": f"Referencias y citas ({estilo})", "descripcion": f"Fuentes pertinentes citadas en formato {estilo}", "peso": 15})
    crits = crits[:max(n, 2)]
    for c in crits:
        c["niveles"] = [{"nombre": nom, "proporcion": p, "descriptor": f"{pre}: {c['descripcion'][0].lower()}{c['descripcion'][1:]}"}
                        for nom, p, pre in NIVELES]
    return normalizar_rubrica({"criterios": crits})


# ---- Calificación
# Calibración en 2 capas: la IA verifica requisitos y elige nivel; el servidor aplica topes
SISTEMA_CALIFICAR = """Eres un docente universitario que califica con una rúbrica de forma justa, consistente y SIN regalar puntos.
Trabajas en 2 pasos y respondes ambos en el mismo JSON.

PASO 1 · VERIFICAR LA GUÍA. Recibes la lista numerada de REQUISITOS DE LA GUÍA. Revisa CADA uno en el trabajo y
márcalo con un estado:
- "CUMPLE": está hecho COMPLETO y correcto, con la evidencia que pide la guía (captura, tabla, consulta, cálculo,
  explicación). Debes poder decir dónde está (página, sección, imagen).
- "PARCIAL": está, pero incompleto, superficial (una línea donde se pedía explicar o analizar), sin la evidencia pedida
  (p. ej. sin la captura o sin el resultado), con errores, o hecho solo en parte (2 de 4 pasos).
- "FALTA": no está, solo se menciona o se copia el enunciado, es un título sin desarrollo, o está totalmente mal.
Reglas duras: lo que no puedes señalar en el trabajo NO existe. Mencionar no es cumplir. No supongas que el estudiante
"lo hizo pero no lo mostró". Si el trabajo llegó por partes, un requisito que no aparece en ninguna parte está en FALTA.
Si no recibes lista de requisitos, devuelve "requisitos": [] y compara con la guía.

PASO 2 · NIVEL DE CADA CRITERIO. Para cada criterio de la rúbrica:
- "requisitos": números de los requisitos de la guía que corresponden a ese criterio ([] si es transversal, como
  redacción, formato o referencias).
- "elaboracion": "BUENA" (desarrollado y explicado con sus palabras, con análisis o interpretación propia),
  "BASICA" (correcto pero escueto: respuestas cortas, poca explicación) o "POBRE" (superficial: respuestas de una
  línea, capturas sueltas sin explicar, texto copiado, o casi vacío).
- "errores_graves": cuántos errores conceptuales serios o incoherencias claras hay (resultados que se contradicen,
  conclusión sin sustento, concepto mal aplicado); 0 si no hay.
- "nivel_id": el nivel cuyo descriptor se cumple REALMENTE, aplicando el NIVEL DE EXIGENCIA del pedido.
- "justificacion" (1-2 frases, máximo 45 palabras): evidencia concreta (actividad, página, dato) y qué del descriptor se cumple o falta;
  nombra los requisitos que faltan o están a medias.
- "errores_menores": cuántos errores de forma hay (ortografía, tipeo, redacción confusa, formato, rótulos); 0 si no hay.
Compara con los descriptores de ESE criterio y con los requisitos de la guía; no exijas cosas que ni el descriptor ni la
guía piden (más ejemplos, un formato no pedido). Si se cumple TODO lo del descriptor de Excelente con buena elaboración,
es Excelente aunque se pueda mejorar. Si el criterio no se aborda, el nivel más bajo. Ante la duda entre dos niveles,
sigue lo que diga el NIVEL DE EXIGENCIA. Si recibes una AUDITORÍA PREVIA, úsala como guía de revisión, pero confirma
cada punto en el trabajo antes de usarlo.

"comentario_general": retroalimentación breve y útil (máximo 90 palabras) (primero lo que falta, luego qué mejorar); no sugieras algo que
el trabajo ya hace.

CALIBRACIÓN (así se califica; respétalo):
- Guía con 10 actividades; el trabajo hace 4 completas, 2 a medias y no hace 4 → trabajo INCOMPLETO: lo no hecho va a
  Insuficiente, lo hecho a medias a En proceso y la nota final queda alrededor de 7-10/20, NUNCA 14 o más.
- Hace todas las actividades pero con respuestas de una línea, sin análisis ni las capturas pedidas → elaboración POBRE
  y requisitos en PARCIAL: como máximo En proceso.
- Hace todo, bien explicado, pero falta la captura de un paso → ese requisito es PARCIAL y su criterio queda en
  Satisfactorio, no en Excelente.
- Hace todo, completo, explicado y coherente → Excelente aunque la redacción tenga detalles menores.

El trabajo llega completo: su texto y tablas (o, si es muy largo, la evidencia extraída de cada parte) y, si las tiene,
sus imágenes (directamente o descritas). Usa todo como evidencia.
FORMATO OBLIGATORIO: en "criterios" va UN objeto por CADA criterio de la rúbrica (todos, aunque no se aborden), con el
criterio_id y un nivel_id EXACTOS de la rúbrica (el nivel_id debe ser uno de los niveles de ESE criterio) y el nombre
del nivel en "nivel". En "requisitos" va el estado de CADA requisito de la guía, en forma compacta: número → estado
(sin explicaciones; lo que falta se nombra en la justificación del criterio).
Responde SOLO con JSON (los números de ejemplo son ilustrativos; usa los de la rúbrica):
{"requisitos":{"1":"CUMPLE","2":"PARCIAL","3":"FALTA"},
 "criterios":[{"criterio_id":<id del criterio>,"requisitos":[1,2],"elaboracion":"BUENA","errores_graves":0,"errores_menores":0,
               "nivel_id":<id de un nivel de ese criterio>,"nivel":"Satisfactorio","justificacion":"..."}],
 "comentario_general":"..."}"""

EXIGENCIAS = {   # clave: (nombre para mostrar, regla para la IA, ¿usa la lista de requisitos de la guía?)
    "ALTO": ("alta", """EXIGENCIA ALTA (docente muy estricto, revisión MINUCIOSA). Revisa TODO el trabajo, requisito por
requisito y dato por dato, sin apuro. No basta con que algo esté: tiene que ser CORRECTO y TENER SENTIDO.
Verifica en concreto:
- Coherencia de datos: las cifras del texto coinciden con las capturas, tablas y gráficos; totales y porcentajes cuadran;
  los resultados son posibles con los datos y la consulta usados.
- Evidencia real: cada captura muestra de verdad lo que el texto afirma (la consulta, el paso, el resultado); no es de
  otra cosa, no está repetida ni ilegible.
- Conceptos: términos y técnicas bien definidos y bien aplicados al caso; nada confundido ni inventado.
- Pertinencia: lo hecho corresponde al caso, los datos y la herramienta de la guía; texto genérico que podría ir en
  cualquier trabajo (o copiado sin relación con los datos) no cuenta como desarrollo.
- Razonamiento: el análisis interpreta los resultados; las conclusiones se desprenden de lo hecho y responden a los
  objetivos de la guía.
- Forma: ortografía, redacción clara, tablas y figuras rotuladas, referencias si la guía las pide.
Cómo contar: "errores_graves" = datos que no cuadran, capturas que no respaldan lo afirmado, conceptos mal aplicados,
conclusiones sin sustento o contradictorias, contenido sin relación con el caso. "errores_menores" = ortografía, tipeo,
redacción confusa, formato, rótulos faltantes, imprecisiones que no cambian el resultado.
Un requisito hecho pero con errores, sin la evidencia pedida o que no tiene sentido es PARCIAL; solo de nombre es FALTA.
Topes:
- Excelente solo si es impecable: todos los requisitos del criterio en CUMPLE, elaboración BUENA, 0 errores graves y
  como mucho 2 errores menores.
- Un requisito PARCIAL, elaboración BASICA o 3 o más errores menores → como máximo Satisfactorio.
- Un requisito en FALTA, 2 PARCIAL, elaboración POBRE o un error grave → como máximo En proceso.
- 2 o más requisitos en FALTA, 2 o más errores graves, o menos de la mitad cumplido → Insuficiente.
- Sin beneficio de la duda: lo no evidenciado no existe; ante la duda entre dos niveles, el MÁS BAJO. En la justificación
  nombra cada error con su ubicación (página, imagen, sección).""", True),
    "BAJO": ("baja", """EXIGENCIA BAJA: TODO lo que pide la guía debe estar hecho (lo que falta NO se regala), pero se
PERDONAN los errores pequeños.
- Se perdonan (no bajan el nivel ni vuelven PARCIAL un requisito): faltas de ortografía y tildes, errores de tipeo,
  redacción algo torpe, formato o presentación imperfectos (márgenes, numeración, estilo de tablas), capturas pequeñas
  pero legibles, redondeos o detalles numéricos que no cambian el resultado, nombres algo distintos a los de la guía.
  No los cuentes en "errores_graves" ni los uses para bajar el nivel.
- NO se perdona: un requisito sin hacer, hecho solo de nombre o copiando el enunciado; un resultado o captura pedida que
  no está; un error conceptual grave (concepto mal aplicado, resultado claramente incorrecto, conclusión que contradice
  los datos).
- Marca PARCIAL solo si falta una parte SUSTANCIAL del requisito (un paso, la captura o el resultado pedido), no por
  detalles de forma.
- Excelente: todos los requisitos del criterio hechos (como mucho uno PARCIAL leve) con explicación al menos BASICA.
- 2 o más requisitos PARCIAL → como máximo Satisfactorio.
- Un requisito en FALTA o elaboración POBRE → como máximo En proceso.
- 3 o más requisitos en FALTA, o menos de la mitad cumplido → Insuficiente.
- Un error grave baja un nivel.
- Ante la duda entre dos niveles por un detalle de forma, el MÁS ALTO; si la duda es porque algo falta, el más bajo.""", True),
}
# Tope de criterios transversales por cobertura global de la guía: (umbral, nivel 0…3)
TOPE_GLOBAL = {
    "ALTO": [(0.40, 3), (0.75, 2), (0.92, 1)],
    "BAJO": [(0.30, 3), (0.60, 2), (0.85, 1)],
}


# Solo hay Alto y Bajo; los valores antiguos (Muy alto, Moderado) se leen como el más cercano
def normalizar_exigencia(v) -> str:
    return "ALTO" if str(v or "").upper() in ("ALTO", "MUY_ALTO") else "BAJO"


# Exigencia alta: antes de calificar, una revisión minuciosa aparte (sin nota) de que todo tenga sentido
SISTEMA_AUDITORIA = """Eres un revisor académico muy minucioso. NO pones nota: revisas a fondo un trabajo universitario
para que otro docente lo califique con EXIGENCIA ALTA. Revisa TODO (cada requisito, cifra, captura, concepto y
conclusión), pero responde de forma BREVE: solo los problemas, sin repetir lo que está bien.
Recibes la rúbrica, la lista numerada de REQUISITOS DE LA GUÍA (si la hay) y el trabajo completo (texto, tablas e
imágenes, o lo extraído de cada parte si es largo).
1) Requisitos: SOLO los que están PARCIAL o FALTA (los que cumplen no los listes), con dónde y qué falta, en máximo
   20 palabras cada uno. Mencionar no es cumplir; lo que no puedes señalar no existe.
2) Hallazgos: cada problema que encuentres, con su ubicación y tipo:
   - GRAVE: cifras que no coinciden entre texto, tablas y capturas; totales o porcentajes que no cuadran; capturas que
     no muestran lo que se afirma; conceptos mal definidos o mal aplicados; conclusiones sin sustento o contradictorias;
     contenido genérico o copiado sin relación con los datos del caso; pasos que no pudieron dar ese resultado.
   - MENOR: ortografía, tipeo, redacción confusa, formato, tablas o figuras sin rótulo, imprecisiones sin efecto.
   Revisa también si el análisis INTERPRETA los resultados o solo los repite, y si las conclusiones responden a los
   objetivos de la guía.
   Máximo 12 hallazgos (los más importantes primero), cada «detalle» en máximo 25 palabras.
3) Cada criterio de la rúbrica: qué tan desarrollado está (BUENA / BASICA / POBRE) y su debilidad principal en máximo
   20 palabras.
Sé concreto y verificable; no inventes problemas ni evidencia.
Responde SOLO con JSON:
{"requisitos":[{"n":1,"estado":"PARCIAL","donde":"pág. 4","detalle":"..."}],
 "hallazgos":[{"tipo":"GRAVE","donde":"pág. 6, imagen 3","detalle":"..."}],
 "criterios":[{"criterio_id":1,"elaboracion":"BASICA","debilidad":"..."}]}"""


SISTEMA_REQUISITOS = """Lees la guía COMPLETA de una actividad universitaria. Haz la lista de TODO lo que la guía pide
hacer o entregar (actividades, pasos, preguntas, consultas, capturas, tablas, análisis, conclusiones, formato,
referencias), en el orden de la guía. Cada ítem corto, concreto y verificable, con su numeración de la guía
(ej. "Actividad 5: drill-down año → trimestre → mes con captura del resultado"). Máximo 40 ítems.
Responde SOLO con JSON: {"requisitos":["...","..."]}"""


# Título de la tarea a partir de la guía: la IA lo lee del encabezado; sin IA, una línea tipo «Práctica 08…» o el archivo
def titulo_guia(texto: str, nombre_archivo: str = "") -> str:
    inicio = (texto or "")[:4000]
    if os.getenv("IA_API_KEY") and inicio.strip():
        def validar(d: dict) -> str:
            t = re.sub(r"\s+", " ", str(d.get("titulo") or "")).strip(" .-–—:")
            if len(t) < 3:
                raise ValueError("falta «titulo»")
            return t[:150]
        try:
            return _preguntar("""Lees el inicio de la guía de una actividad universitaria. Devuelve el TÍTULO de la actividad
como lo pondría el docente en su lista de tareas: el tipo y número si los tiene (Práctica 08, Laboratorio 4, Sesión 5…)
y el tema, por ejemplo «Práctica 08: Gestión de servicios con ITIL (parte II)». No incluyas la universidad, la
facultad, el curso, el docente, el semestre ni fechas. Máximo 120 caracteres, en el idioma de la guía.
Responde SOLO con JSON: {"titulo":"..."}""", f"Inicio de la guía:\n{inicio}", validar, intentos=2, max_tokens=200)
        except Exception:
            pass
    for linea in inicio.splitlines()[:60]:
        l = re.sub(r"\s+", " ", linea).strip(" .-–—:")
        if 6 <= len(l) <= 150 and re.search(r"(gu[ií]a|pr[aá]ctica|laboratorio|sesi[oó]n|tarea|actividad|taller|proyecto)", l, re.I):
            return l
    nombre = re.sub(r"^\d{10,}_", "", Path(nombre_archivo).stem)       # sin el prefijo numérico que se agrega al guardar
    return re.sub(r"[_]+", " ", nombre).strip() or "Nueva tarea"


def usa_requisitos(exigencia: str) -> bool:
    return EXIGENCIAS[normalizar_exigencia(exigencia)][2]


# Lista de todo lo que pide la guía (se verifica uno por uno al calificar); queda en caché
def requisitos_guia(doc_guia, progreso=None) -> list[str]:
    if progreso:
        AVISO_MODELO.set(progreso)
    if not os.getenv("IA_API_KEY") or not doc_guia.texto.strip():
        return []
    clave = ["requisitos", doc_guia.texto]

    def pedir():
        contenido, _ = _contexto(doc_guia, "guia")

        def validar(d: dict) -> list[str]:
            lista = [str(x).strip() for x in d["requisitos"] if str(x).strip()]
            if not lista:
                raise ValueError("la lista de requisitos está vacía")
            return lista[:40]
        return _preguntar(SISTEMA_REQUISITOS, _mensaje("Haz la lista de requisitos de esta guía.", contenido), validar)
    return _paso(progreso, "requisitos", "Revisando todo lo que pide la guía", clave, lambda: _cacheado(clave, pedir),
                 lambda r: f"{len(r)} requisitos: " + "; ".join(r[:5]) + ("…" if len(r) > 5 else ""))()


def texto_rubrica(rubrica: dict) -> str:
    return "=== RÚBRICA ===\n" + "\n".join(
        f"- criterio_id={c['id']} «{c['nombre']}» ({float(c['peso']):g} %): {c['descripcion']}\n" +
        "\n".join(f"    nivel_id={n['id']} {n['nombre']}: {n['descriptor']}" for n in c["niveles"])
        for c in rubrica["criterios"])


def _estado(v) -> str:
    v = _norm(str(v or "")).upper()
    if v.startswith("CUMPL") or v in ("SI", "OK", "COMPLETO"):
        return "CUMPLE"
    if v.startswith(("FALT", "NO", "AUSENT")):
        return "FALTA"
    return "PARCIAL"


def _elaboracion(v) -> str:
    v = _norm(str(v or "")).upper()
    return "BUENA" if v.startswith("BUEN") else "POBRE" if v.startswith(("POBR", "MAL")) else "BASICA"


# Comprueba que la IA eligió un nivel válido para cada criterio y que verificó los requisitos de la guía
def _entero(v) -> int | None:
    m = re.search(r"-?\d+", str(v if v is not None else ""))
    return int(m.group()) if m else None


# Criterio al que se refiere la IA: por id; si no, por nombre o por posición (1…n)
def _buscar_criterio(x: dict, criterios: list[dict]) -> dict | None:
    por_id = {c["id"]: c for c in criterios}
    cid = _entero(x.get("criterio_id", x.get("id")))
    if cid in por_id:
        return por_id[cid]
    nombre = _norm(str(x.get("criterio") or x.get("nombre") or "")).strip()
    if nombre:
        for c in criterios:
            if _norm(c["nombre"]).strip() == nombre:
                return c
    if cid is not None and 1 <= cid <= len(criterios):
        return criterios[cid - 1]
    return None


# Nivel elegido: por id del criterio; si no, por nombre («Satisfactorio») o por orden (1 = el más alto)
def _buscar_nivel(x: dict, criterio: dict) -> int | None:
    niveles = sorted(criterio["niveles"], key=lambda n: -float(n["proporcion"]))
    nid = _entero(x.get("nivel_id"))
    if nid in {n["id"] for n in niveles}:
        return nid
    nombre = _norm(str(x.get("nivel") or x.get("nivel_nombre") or "")).strip()
    for n in niveles:
        if nombre and _norm(n["nombre"]).strip() == nombre:
            return n["id"]
    if nid is not None and 1 <= nid <= len(niveles):
        return niveles[nid - 1]["id"]
    return None


# Comprueba que la IA eligió un nivel válido para cada criterio y que verificó los requisitos de la guía.
# Junta lo válido de cada intento: si en un reintento solo manda lo que faltaba, se completa con lo anterior.
def validar_calificacion(rubrica: dict, n_requisitos: int = 0):
    criterios = rubrica["criterios"]
    acum = {"reqs": {}, "det": {}, "comentario": ""}

    def validar(data: dict) -> dict:
        if not isinstance(data, dict):
            raise ValueError("la respuesta debe ser un objeto JSON")
        lista_req = data.get("requisitos") or []
        if isinstance(lista_req, dict):
            lista_req = [{"n": k, **(v if isinstance(v, dict) else {"estado": v})} for k, v in lista_req.items()]
        for x in lista_req:
            if not isinstance(x, dict):
                continue
            n = _entero(x.get("n"))
            if n is not None and 1 <= n <= n_requisitos:
                acum["reqs"][n] = {"estado": _estado(x.get("estado")), "evidencia": str(x.get("evidencia") or "").strip()}
        lista_crit = data.get("criterios") or []
        if isinstance(lista_crit, dict):
            lista_crit = [{"criterio_id": k, "nombre": k, **v} for k, v in lista_crit.items() if isinstance(v, dict)]   # clave = id o nombre
        for x in lista_crit:
            if not isinstance(x, dict):
                continue
            c = _buscar_criterio(x, criterios)
            nid = _buscar_nivel(x, c) if c else None
            if c and nid:
                acum["det"][c["id"]] = {"nivel_id": nid, "justificacion": str(x.get("justificacion") or "").strip(),
                                        "requisitos_ia": x.get("requisitos") or [],
                                        "elaboracion": _elaboracion(x.get("elaboracion")),
                                        "errores": max(0, _entero(x.get("errores_graves")) or 0),
                                        "menores": max(0, _entero(x.get("errores_menores")) or 0)}
        if str(data.get("comentario_general") or "").strip():
            acum["comentario"] = str(data["comentario_general"]).strip()
        reqs, problemas = acum["reqs"], []
        if n_requisitos and len(reqs) < 0.9 * n_requisitos:
            sin = [n for n in range(1, n_requisitos + 1) if n not in reqs]
            problemas.append(f"no verificaste los requisitos {sin[:20]}; inclúyelos en «requisitos»")
        faltan = [c for c in criterios if c["id"] not in acum["det"]]
        if faltan:
            problemas.append("faltan o son inválidos los criterios " + "; ".join(
                f"criterio_id={c['id']} «{c['nombre']}» (nivel_id válidos: " +
                ", ".join(f"{n['id']}={n['nombre']}" for n in c["niveles"]) + ")" for c in faltan) +
                ". Puedes responder SOLO lo que falta; lo demás ya quedó registrado")
        if problemas:
            raise ValueError(" · ".join(problemas))
        det = {}
        for cid, d in acum["det"].items():
            det[cid] = {**{k: v for k, v in d.items() if k != "requisitos_ia"},
                        "requisitos": sorted({n for r in (d["requisitos_ia"] if isinstance(d["requisitos_ia"], list) else [])
                                              if (n := _entero(r)) is not None and n in reqs})}
        return {"detalles": det, "comentario": acum["comentario"], "requisitos": dict(reqs)}
    return validar


# Nivel máximo permitido (0 Excelente … 3 Insuficiente) para un criterio y los motivos
def _tope_criterio(exigencia: str, f: int, p: int, total: int, elab: str, err: int, menores: int = 0) -> tuple[int, list[str]]:
    r = (total - f - 0.5 * p) / total if total else 1.0
    t, motivos = 0, []

    def subir(nivel: int, motivo: str):
        nonlocal t
        t = max(t, nivel)
        motivos.append(motivo)
    mitad = bool(total) and r < 0.5
    if exigencia == "BAJO":                 # todo debe estar; se perdonan los errores de forma
        if p >= 2:
            subir(1, f"{p} requisitos a medias")
        if f >= 1:
            subir(2, f"{f} requisito(s) sin hacer")
        if elab == "POBRE":
            subir(2, "elaboración pobre")
        if f >= 3 or mitad:
            subir(3, "menos de la mitad cumplido" if mitad else f"{f} requisitos sin hacer")
        if err >= 1:
            subir(min(3, t + 1), f"{err} error(es) grave(s)")
        return t, motivos
    # ALTO: revisión minuciosa, también cuentan los errores de forma
    if p >= 1:
        subir(1, f"{p} requisito(s) a medias")
    if elab == "BASICA":
        subir(1, "elaboración básica")
    if menores >= 3:
        subir(1, f"{menores} errores de forma")
    if f >= 1:
        subir(2, f"{f} requisito(s) sin hacer")
    if p >= 2:
        subir(2, f"{p} requisitos a medias")
    if elab == "POBRE":
        subir(2, "elaboración pobre")
    if err >= 1:
        subir(2, f"{err} error(es) grave(s)")
    if f >= 2 or mitad:
        subir(3, "menos de la mitad cumplido" if mitad else f"{f} requisitos sin hacer")
    if err >= 2:
        subir(3, f"{err} errores graves")
    return t, motivos


# Aplica los topes de exigencia (solo baja niveles) y agrega al comentario el resumen de requisitos
def aplicar_exigencia(rubrica: dict, res: dict, exigencia: str, requisitos: list[str] | None) -> dict:
    exigencia = normalizar_exigencia(exigencia)
    reqs, nombre_exig = res.get("requisitos") or {}, EXIGENCIAS[exigencia][0]
    cobertura = (sum(1 if v["estado"] == "CUMPLE" else 0.5 if v["estado"] == "PARCIAL" else 0 for v in reqs.values())
                 / len(reqs)) if reqs else None
    tope_global = 0
    if cobertura is not None:
        for umbral, nivel in TOPE_GLOBAL[exigencia]:
            if cobertura < umbral:
                tope_global = max(tope_global, nivel)
    for c in rubrica["criterios"]:
        d = res["detalles"][c["id"]]
        niveles = sorted(c["niveles"], key=lambda n: -float(n["proporcion"]))
        idx = next(i for i, n in enumerate(niveles) if n["id"] == d["nivel_id"])
        propios = [reqs[n]["estado"] for n in d.get("requisitos", []) if n in reqs]
        f, p = propios.count("FALTA"), propios.count("PARCIAL")
        tope, motivos = _tope_criterio(exigencia, f, p, len(propios), d.get("elaboracion", "BASICA"), d.get("errores", 0),
                                       d.get("menores", 0))
        if tope_global > tope and not propios:      # criterios transversales (redacción, formato…): según toda la guía
            tope = tope_global
            motivos.append(f"el trabajo cumple solo el {round(cobertura * 100)} % de la guía")
        nuevo = min(max(idx, tope), len(niveles) - 1)
        if nuevo > idx:
            faltan = [str(n) for n in d.get("requisitos", []) if reqs.get(n, {}).get("estado") == "FALTA"]
            detalle = "; ".join(dict.fromkeys(motivos)) + (f" (req. {', '.join(faltan)})" if faltan else "")
            d["justificacion"] = (f"{d['justificacion']} [Ajustado de «{niveles[idx]['nombre']}» a "
                                  f"«{niveles[nuevo]['nombre']}» por exigencia {nombre_exig}: {detalle}.]").strip()
            d["nivel_id"] = niveles[nuevo]["id"]
            d["ajustado"] = True
    if reqs and requisitos:
        ok = [n for n, v in sorted(reqs.items()) if v["estado"] == "CUMPLE"]
        med = [n for n, v in sorted(reqs.items()) if v["estado"] == "PARCIAL"]
        no = [n for n, v in sorted(reqs.items()) if v["estado"] == "FALTA"]
        corto = lambda n: f"{n}. {requisitos[n - 1][:90]}"
        lineas = [f"Requisitos de la guía: {len(ok)} de {len(reqs)} cumplidos, {len(med)} a medias, {len(no)} sin hacer "
                  f"(cobertura {round(cobertura * 100)} %)."]
        if no:
            lineas.append("Sin hacer: " + " · ".join(corto(n) for n in no[:12]) + (" …" if len(no) > 12 else ""))
        if med:
            lineas.append("A medias: " + " · ".join(corto(n) for n in med[:12]) + (" …" if len(med) > 12 else ""))
        res["resumen_requisitos"] = lineas[0]
        res["comentario"] = (res["comentario"] + "\n\n" + "\n".join(lineas)).strip()
    return res


# Nivel elegido por criterio con sus puntos (para la pantalla en vivo)
def resumen_criterios(rubrica: dict, res: dict) -> list[dict]:
    niveles = {n["id"]: (c, n) for c in rubrica["criterios"] for n in c["niveles"]}
    salida = []
    for d in res["detalles"].values():
        c, n = niveles[d["nivel_id"]]
        salida.append({"criterio": c["nombre"], "nivel": n["nombre"], "max": round(float(c["peso"]) / 5, 2),
                       "pts": round(float(c["peso"]) / 5 * float(n["proporcion"]), 2), "justificacion": d["justificacion"]})
    return salida


# Trabajo sin texto propio (solo capturas, sin nombre ni explicación): nota 0 en todos los criterios
MIN_PALABRAS = int(os.getenv("IA_MIN_PALABRAS", "30"))


def palabras_propias(doc) -> int:
    n = 0
    for _, texto in doc.bloques:
        for l in texto.splitlines():
            l = l.strip()
            if (not l or l.startswith("---") or " | " in l or l.startswith("[Gráfico")
                    or re.fullmatch(r"\[(Imagen|Tabla)[^\]]*\]", l)):
                continue
            n += len(re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ0-9]+", l))
    return n


def sin_texto(rubrica: dict, palabras: int) -> dict:
    motivo = (f"El trabajo no tiene texto propio ({palabras} palabra(s)): solo capturas, sin nombre, explicación ni "
              "análisis. Sin desarrollo escrito no se puede evidenciar el criterio.")
    detalles = {}
    for c in rubrica["criterios"]:
        bajo = min(c["niveles"], key=lambda n: float(n["proporcion"]))
        detalles[c["id"]] = {"nivel_id": bajo["id"], "justificacion": motivo, "elaboracion": "POBRE", "errores": 0, "requisitos": []}
    return {"detalles": detalles, "requisitos": {},
            "comentario": "Nota 0: el trabajo solo contiene capturas, sin texto propio (ni nombre, ni explicación de los "
                          "pasos, ni análisis de resultados). Entrega el informe con tu nombre y explica con tus palabras "
                          "qué hiciste en cada paso y qué muestran los resultados."}


# Califica un trabajo con la rúbrica y la exigencia: (resultado, modelo, info del análisis)
def calificar(doc, rubrica: dict, guia: str, con_imagenes: bool = False, exigencia: str = "BAJO",
              requisitos: list[str] | None = None, progreso=None) -> tuple[dict, str, dict]:
    exigencia = normalizar_exigencia(exigencia)
    nombre_exig, regla, con_requisitos = EXIGENCIAS[exigencia]
    if progreso:
        AVISO_MODELO.set(progreso)
    propias = palabras_propias(doc)
    if propias < MIN_PALABRAS:       # solo capturas o casi nada escrito: 0 en todo, en cualquier exigencia (sin gastar IA)
        txt = f"Revisando el texto del trabajo: solo {propias} palabra(s) escritas"
        _avisar(progreso, tipo="paso", id="final", texto=txt, estado="en_curso")
        res = sin_texto(rubrica, propias)
        _avisar(progreso, tipo="paso", id="final", texto=txt, estado="listo", detalle=res["comentario"])
        _avisar(progreso, tipo="criterios", lista=resumen_criterios(rubrica, res))
        return res, "regla: sin texto", {}
    if not os.getenv("IA_API_KEY"):
        txt = "Calificando con reglas (modo demo-local, sin IA)"
        _avisar(progreso, tipo="paso", id="final", texto=txt, estado="en_curso")
        res = _calificar_local(rubrica, doc.texto, exigencia)
        _avisar(progreso, tipo="paso", id="final", texto=txt, estado="listo")
        _avisar(progreso, tipo="criterios", lista=resumen_criterios(rubrica, res))
        return res, "demo-local", {}
    requisitos = requisitos if con_requisitos else None
    foco = texto_rubrica(rubrica)
    if requisitos:
        foco += ("\n\n=== REQUISITOS DE LA GUÍA (verifica CADA uno: CUMPLE / PARCIAL / FALTA) ===\n" +
                 "\n".join(f"{i}. {r}" for i, r in enumerate(requisitos, 1)))
        guia_txt = ""
    else:
        guia_txt = f"\n\n=== GUÍA DE LA ACTIVIDAD (resumen) ===\n{guia[:6000]}"
    texto_final = f"Verificando la guía punto por punto y eligiendo el nivel de cada criterio (exigencia {nombre_exig})"
    texto_audit = "Revisión minuciosa: verificando que cifras, capturas, conceptos y conclusiones tengan sentido"
    alta = exigencia == "ALTO"
    inicio = time.time()
    marca_limite = LIMITE.set(inicio + PRESUPUESTO_ALTO if alta else None)
    try:
        contenido, info = _contexto(doc, "trabajo", foco, progreso, texto_final,
                                    previos=[("auditoria", texto_audit)] if alta else [], describir=alta)
        info["claves_temporales"] = []
        if alta:                                    # exigencia alta: primero una revisión aparte, sin nota
            pedido = _mensaje(f"{foco}{guia_txt}\n\nRevisa a fondo este trabajo (sin poner nota).", contenido)
            clave_audit = ["auditoria", SISTEMA_AUDITORIA, json.dumps(pedido, ensure_ascii=False)]
            info["claves_temporales"].append(clave_audit)
            info["llamadas"] += 1
            # la revisión tiene su propio tope: deja al menos 4 min para la calificación final
            tope_audit = inicio + PRESUPUESTO_ALTO - 240
            ya_hecha = _archivo_cache(clave_audit).exists()
            marca = LIMITE.set(tope_audit)
            try:
                if not ya_hecha and time.time() > tope_audit - 45:
                    raise RuntimeError("sin tiempo para la revisión aparte")
                auditoria = _paso(progreso, "auditoria", texto_audit, clave_audit, lambda: _preguntar(
                    SISTEMA_AUDITORIA, pedido, _validar_auditoria, intentos=1, clave=clave_audit, max_tokens=2500),
                    _resumen_auditoria)()
            except RuntimeError:            # si la revisión aparte falla, se califica igual (la exigencia alta ya es estricta)
                auditoria = None
                _avisar(progreso, tipo="paso", id="auditoria", texto=texto_audit, estado="listo",
                        detalle="No se pudo hacer a tiempo la revisión aparte; la calificación la incluye en su propio análisis.")
            finally:
                LIMITE.reset(marca)
            if auditoria:
                contenido = contenido + [{"type": "text", "text": "=== AUDITORÍA PREVIA (revisión minuciosa del trabajo; "
                                          "confirma cada punto en el trabajo) ===\n" + json.dumps(auditoria, ensure_ascii=False)}]
        cabecera = f"{foco}\n\n=== NIVEL DE EXIGENCIA ===\n{regla}{guia_txt}"
        mensaje = _mensaje(cabecera, contenido)
        clave_final = ["final", SISTEMA_CALIFICAR, json.dumps(mensaje, ensure_ascii=False)]
        info["claves_temporales"].append(clave_final)
        res = _paso(progreso, "final", texto_final, clave_final, lambda: aplicar_exigencia(rubrica, _preguntar(
            SISTEMA_CALIFICAR, mensaje, validar_calificacion(rubrica, len(requisitos or [])),
            intentos=2 if alta else 3, clave=clave_final, max_tokens=SALIDA_CALIFICAR),
            exigencia, requisitos),
            lambda r: ((r.get("resumen_requisitos", "") + " ") if r.get("resumen_requisitos") else "") + r["comentario"][:300])()
    except RuntimeError as e:
        if con_imagenes and doc.imagenes and "no puede con este pedido" in str(e) and len(proveedores()) == 1:
            raise _aviso_imagenes(e) from e
        raise
    finally:
        LIMITE.reset(marca_limite)
    _avisar(progreso, tipo="criterios", lista=resumen_criterios(rubrica, res))
    return res, modelo_activo(), info


# Tras guardar la nota se borra la respuesta final guardada: así «volver a calificar» pide una nueva
def olvidar_final(info: dict) -> None:
    for clave in (info or {}).get("claves_temporales", []):
        _archivo_cache(clave).unlink(missing_ok=True)


def _validar_auditoria(d: dict) -> dict:
    if not isinstance(d, dict) or not any(isinstance(d.get(k), list) and d.get(k) for k in ("requisitos", "hallazgos", "criterios")):
        raise ValueError("faltan «requisitos», «hallazgos» y «criterios»")
    return d


def _resumen_auditoria(d: dict) -> str:
    h = [x for x in d.get("hallazgos") or [] if isinstance(x, dict)]
    graves = [x for x in h if str(x.get("tipo", "")).upper().startswith("GRAV")]
    txt = f"{len(graves)} problema(s) grave(s) y {len(h) - len(graves)} menor(es) encontrados"
    return txt + (": " + "; ".join(str(x.get("detalle", ""))[:120] for x in graves[:3]) if graves else "")


# Sin IA: reglas simples (secciones presentes, citas, cobertura de palabras clave)
def _calificar_local(rubrica: dict, trabajo: str, exigencia: str = "BAJO") -> dict:
    f = 1.2 if normalizar_exigencia(exigencia) == "ALTO" else 1.0   # más exigencia = umbrales más altos
    t = _norm(trabajo)
    ignorar = {"desarrolla", "evidencia", "correctamente", "documento", "criterio", "formato", "solicitado", "incluye"}
    det = {}
    for c in rubrica["criterios"]:
        nombre = _norm(c["nombre"])
        if "estructura" in nombre or "redaccion" in nombre:
            hallados = [s for s in SECCIONES if s in t]
            cob, motivo = len(hallados) / len(SECCIONES), f"incluye {len(hallados)} de {len(SECCIONES)} secciones esperadas"
        elif "referenc" in nombre or "cita" in nombre:
            citas = len(set(re.findall(r"\[(\d{1,3})\]", trabajo)))
            cob, motivo = min(citas / 5, 1), f"tiene {citas} referencia(s) numeradas distintas (se esperan al menos 5)"
        else:
            claves = {w for w in re.findall(r"[a-z]{5,}", _norm(f"{c['nombre']} {c['descripcion']}")) if w not in ignorar}
            hallados = sorted(w for w in claves if w in t)
            cob = max(len(hallados) / len(claves) if claves else 0, min(len(t) / 6000, 1) * 0.5)   # + extensión del trabajo
            motivo = f"menciona {len(hallados)} de {len(claves)} conceptos clave" + (f" ({', '.join(hallados[:5])})" if hallados else "")
        if len(t) < 300:
            cob, motivo = 0, "casi no tiene texto legible"
        niveles = sorted(c["niveles"], key=lambda n: -float(n["proporcion"]))
        i = 0 if cob >= min(0.8 * f, 0.95) else 1 if cob >= 0.55 * f else 2 if cob >= 0.25 * f else len(niveles) - 1
        n = niveles[min(i, len(niveles) - 1)]
        det[c["id"]] = {"nivel_id": n["id"], "justificacion": f"(demo-local) El trabajo {motivo}."}
    return {"detalles": det, "comentario": "Calificación preliminar generada sin IA (modo demo). Revísala antes de confirmar."}
