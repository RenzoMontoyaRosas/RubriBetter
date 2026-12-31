# Autoría del trabajo: detectores estadísticos de IA (GPTZero, Sapling, Winston), estimación local por estilo
# y metadatos del archivo (tiempo de edición, guardados, sesiones). Es un indicio para el docente, nunca una prueba.
import hashlib
import json
import os
import re
import statistics
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

CACHE = Path(__file__).resolve().parents[1] / "uploads" / "cache" / "autoria"
LIMA = timezone(timedelta(hours=-5))
MIN_CARACTERES = 300          # menos que esto: los detectores no son confiables
ESPERA = 90


# ---- Texto que se manda a los detectores: solo la prosa (sin tablas, marcas de imagen ni títulos sueltos)
def texto_prosa(doc) -> str:
    lineas = []
    for _, texto in doc.bloques:
        for l in texto.splitlines():
            l = l.strip()
            if (not l or " | " in l or re.fullmatch(r"\[(Imagen|Tabla|Gráfico)[^\]]*\]", l) or l.startswith("[Gráfico")
                    or l.startswith("---") or len(l.split()) < 4):
                continue
            lineas.append(l)
    return "\n".join(lineas)


# ---- Caché en disco (cada consulta a un detector se paga una sola vez por texto)
def _cache(nombre: str, texto: str, fn):
    archivo = CACHE / (hashlib.sha256(f"{nombre}\x1f{texto}".encode()).hexdigest()[:40] + ".json")
    try:
        return {**json.loads(archivo.read_text(encoding="utf-8")), "cache": True}
    except (OSError, ValueError):
        pass
    res = fn()
    try:
        CACHE.mkdir(parents=True, exist_ok=True)
        archivo.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return res


# Detector sin cupo (límite diario/mensual, créditos o prueba vencida): se pausa sin molestar al docente
class SinCupo(RuntimeError):
    pass


CUPO = re.compile(r"limit|quota|exceed|credit|usage|expired|expir|trial|subscri|plan|insufficient|too many", re.I)


def _error_http(r: httpx.Response) -> str:
    if r.status_code in (402, 429) or (r.status_code in (400, 401, 403) and CUPO.search(r.text or "")):
        raise SinCupo(f"{r.status_code}: {r.text[:160]}")
    motivo = {401: "clave inválida", 403: "acceso denegado"}.get(r.status_code)
    return f"respondió {r.status_code}" + (f" ({motivo})" if motivo else f": {r.text[:160]}")


# Pausas por falta de cupo: no se vuelve a llamar a ese detector hasta el día siguiente
PAUSAS = CACHE / "pausas.json"


def _pausas() -> dict:
    try:
        datos = json.loads(PAUSAS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    ahora = datetime.now(timezone.utc).isoformat()
    return {k: v for k, v in datos.items() if v > ahora}


def _pausar(nombre: str) -> None:
    manana = (datetime.now(timezone.utc) + timedelta(days=1)).replace(hour=0, minute=5, second=0, microsecond=0)
    datos = {**_pausas(), nombre: manana.isoformat()}
    try:
        CACHE.mkdir(parents=True, exist_ok=True)
        PAUSAS.write_text(json.dumps(datos), encoding="utf-8")
    except OSError:
        pass


def _gptzero(texto: str) -> dict:
    r = httpx.post("https://api.gptzero.me/v2/predict/text", timeout=ESPERA,
                   headers={"x-api-key": os.getenv("GPTZERO_API_KEY", ""), "Content-Type": "application/json",
                            "Accept": "application/json"},
                   json={"document": texto[:50000], "multilingual": True})
    if r.status_code >= 400:
        raise RuntimeError(_error_http(r))
    d = r.json()["documents"][0]
    p = d.get("class_probabilities") or {}
    ia, mixto, humano = float(p.get("ai", 0)), float(p.get("mixed", 0)), float(p.get("human", 0))
    oraciones = [(o.get("sentence", ""), float(o.get("generated_prob", 0))) for o in d.get("sentences") or []]
    return {"pct_ia": round(100 * (ia + mixto / 2)), "detalle": f"IA {round(ia * 100)} % · mixto {round(mixto * 100)} % · "
            f"humano {round(humano * 100)} %" + (f" · confianza {d['confidence_category']}" if d.get("confidence_category") else ""),
            "oraciones": oraciones}


def _sapling(texto: str) -> dict:
    r = httpx.post("https://api.sapling.ai/api/v1/aidetect", timeout=ESPERA,
                   json={"key": os.getenv("SAPLING_API_KEY", ""), "text": texto[:200000], "sent_scores": True})
    if r.status_code >= 400:
        raise RuntimeError(_error_http(r))
    d = r.json()
    frac = d.get("ai_fraction")
    oraciones = [(o.get("sentence", ""), float(o.get("score", 0))) for o in d.get("sentence_scores") or []]
    return {"pct_ia": round(100 * float(d["score"])),
            "detalle": (f"{round(100 * float(frac))} % del texto marcado como IA" if frac is not None else "") +
                       (" · poca confianza (texto corto o en listas)" if d.get("low_confidence") else ""),
            "oraciones": oraciones}


def _winston(texto: str) -> dict:
    r = httpx.post("https://api.gowinston.ai/v2/ai-content-detection", timeout=ESPERA,
                   headers={"Authorization": f"Bearer {os.getenv('WINSTON_API_KEY', '')}", "Content-Type": "application/json"},
                   json={"text": texto[:150000], "language": "es", "sentences": True, "version": "latest"})
    if r.status_code >= 400:
        raise RuntimeError(_error_http(r))
    d = r.json()
    sents = d.get("sentences") or []
    if isinstance(sents, dict):
        sents = sents.get("sentences") or list(sents.values())
    oraciones = [(o.get("text", ""), 1 - float(o.get("score", 100)) / 100) for o in sents if isinstance(o, dict)]
    return {"pct_ia": round(100 - float(d["score"])), "detalle": f"puntaje humano {d['score']}/100", "oraciones": oraciones}


DETECTORES = [("GPTZero", "GPTZERO_API_KEY", _gptzero), ("Sapling", "SAPLING_API_KEY", _sapling),
              ("Winston AI", "WINSTON_API_KEY", _winston)]


def detectores_configurados() -> list[str]:
    if os.getenv("DETECTORES_IA", "1") == "0":
        return []
    return [n for n, clave, _ in DETECTORES if os.getenv(clave)]


def _consultar(nombre: str, fn, texto: str) -> dict:
    try:
        return {"nombre": nombre, **_cache(nombre, texto, lambda: fn(texto))}
    except SinCupo:
        _pausar(nombre)
        return {"nombre": nombre, "pausado": True}
    except httpx.TransportError as e:
        return {"nombre": nombre, "error": f"sin conexión ({type(e).__name__})"}
    except Exception as e:
        return {"nombre": nombre, "error": str(e)[:200]}


# ---- Estimación local por estilo (sin internet ni costo): rasgos típicos del texto generado por IA en español
MULETILLAS = [
    "es importante destacar", "es importante mencionar", "es importante señalar", "cabe destacar", "cabe mencionar",
    "cabe señalar", "vale la pena", "en conclusión", "en resumen", "en síntesis", "en definitiva", "en este sentido",
    "en el ámbito de", "juega un papel", "desempeña un papel", "papel fundamental", "papel crucial", "rol fundamental",
    "de manera eficiente", "de manera efectiva", "de forma eficiente", "de forma efectiva", "a su vez", "no solo",
    "sino también", "permite optimizar", "toma de decisiones", "mejora continua", "valor agregado", "en la actualidad",
    "hoy en día", "en un mundo", "cada vez más", "fundamental para", "clave para", "crucial para", "garantizar",
    "optimizar", "potenciar", "robusto", "integral", "sinergia", "panorama", "facilita", "asimismo", "por ende",
]
CONECTORES = ("además", "asimismo", "por otro lado", "en este sentido", "por lo tanto", "en conclusión", "en resumen",
              "finalmente", "por último", "de esta manera", "de este modo", "en primer lugar", "en segundo lugar",
              "sin embargo", "no obstante", "por consiguiente", "en definitiva", "cabe destacar", "es importante")
SIN_TILDE = ["informacion", "tambien", "ademas", "analisis", "segun", "despues", "grafico", "numero", "pagina", "metodo",
             "solucion", "implementacion", "gestion", "evaluacion", "funcion", "relacion", "aplicacion", "proposito",
             "tecnica", "practica", "basico", "dinamico", "rapido", "facil", "util", "ultimo", "unico", "economico"]


def _clamp(x: float) -> float:
    return max(0.0, min(1.0, x))


def estilo_local(texto: str) -> dict:
    palabras = re.findall(r"[A-Za-zÁÉÍÓÚÜÑáéíóúüñ]+", texto)
    n = len(palabras)
    if n < 150:
        return {"pct_ia": None, "senales": [f"texto muy corto para estimar ({n} palabras)"]}
    bajo = texto.lower()
    oraciones = [o for o in re.split(r"(?<=[.!?])\s+|\n+", texto) if len(o.split()) >= 3]
    largos = [len(o.split()) for o in oraciones]
    cv = statistics.pstdev(largos) / statistics.mean(largos) if len(largos) >= 5 else 0.7
    parrafos = [len(p.split()) for p in texto.splitlines() if len(p.split()) >= 20]
    cv_par = statistics.pstdev(parrafos) / statistics.mean(parrafos) if len(parrafos) >= 4 else 0.6
    mulet = sum(bajo.count(m) for m in MULETILLAS)
    tasa_mulet = mulet * 1000 / n
    con_conector = sum(1 for o in oraciones if o.strip().lower().startswith(CONECTORES))
    frac_con = con_conector / len(oraciones) if oraciones else 0
    sin_tilde = sum(len(re.findall(rf"\b{w}\b", bajo)) for w in SIN_TILDE)
    markdown = len(re.findall(r"\*\*[^*\n]+\*\*|^#{1,4} |^\s*[-*] \*\*", texto, re.M))
    rayas = texto.count("—")
    rasgos = [   # (puntaje 0-1, peso, señal para mostrar)
        (_clamp((0.75 - cv) / 0.35), 0.25, f"largo de oraciones muy parejo (variación {cv:.2f}; lo humano suele pasar de 0,6)"),
        (_clamp(tasa_mulet / 6), 0.25, f"{mulet} frase(s) muletilla típicas de IA ({tasa_mulet:.1f} por cada 1000 palabras)"),
        (_clamp((frac_con - 0.08) / 0.25), 0.15, f"{round(frac_con * 100)} % de las oraciones empiezan con un conector («Además», «Asimismo»…)"),
        (_clamp((0.55 - cv_par) / 0.35), 0.10, f"párrafos de largo muy parecido (variación {cv_par:.2f})"),
        (1.0 if sin_tilde == 0 and n > 400 else 0.0, 0.10, "ninguna falta de tildes en palabras comunes (raro en un texto escrito a mano)"),
        (_clamp(markdown / 3 + rayas / 10), 0.15, f"restos de formato de chat: {markdown} marca(s) tipo **negrita**/## y {rayas} raya(s) «—»"),
    ]
    pct = round(100 * sum(p * w for p, w, _ in rasgos) / sum(w for _, w, _ in rasgos))
    return {"pct_ia": pct, "palabras": n, "senales": [s for p, _, s in sorted(rasgos, key=lambda r: -r[0] * r[1]) if p >= 0.4]}


# ---- Alternativa gratuita: la IA que ya usa RubriBetter estima, por el estilo, si el texto parece generado por IA
SISTEMA_ESTIMAR = """Eres un perito en reconocer texto generado por IA (ChatGPT, Gemini, Claude…) en trabajos universitarios
en español. Lees un fragmento del trabajo de un estudiante y estimas qué probabilidad hay de que la MAYOR PARTE del texto
haya sido generada por IA. No calificas el contenido ni si está bien o mal.
Señales de IA: redacción pulida y uniforme de principio a fin; oraciones de largo parecido; conectores en serie
(«Además», «Asimismo», «Por otro lado», «En conclusión»); frases hechas («juega un papel fundamental», «cabe destacar»,
«en el ámbito de», «permite optimizar»); listas simétricas de 3 a 5 puntos con «Término: explicación»; tono
enciclopédico y genérico que podría ir en cualquier trabajo; ausencia total de errores; restos de formato de chat
(**negritas**, ##, rayas «—»); afirmaciones generales sin datos concretos del caso.
Señales humanas: errores de tipeo o tildes; frases torpes o repetidas; ritmo irregular; primera persona sobre lo que hizo
(«me salió», «no entendí», «probé»); detalles concretos y específicos de su ejecución (cifras, nombres de archivos,
problemas que tuvo); opiniones propias; cambios de estilo naturales.
Cuidado: escribir bien NO es prueba de IA; un estudiante cuidadoso puede escribir formal. Sé prudente: da más de 70
solo si hay varias señales claras y casi ninguna humana; da menos de 30 si hay señales humanas claras.
Responde SOLO con JSON: {"pct_ia": <entero 0-100>, "senales": ["señal concreta con un ejemplo breve", "..."],
"frases": ["hasta 5 frases del texto, copiadas tal cual, que más suenan a IA"]}"""


def _muestra(texto: str, maximo: int = 14000) -> str:
    if len(texto) <= maximo:
        return texto
    t = maximo // 3
    medio = len(texto) // 2
    return f"{texto[:t]}\n[…]\n{texto[medio - t // 2:medio + t // 2]}\n[…]\n{texto[-t:]}"


def estimacion_ia(texto: str) -> dict | None:
    if not os.getenv("IA_API_KEY"):
        return None
    from . import ia

    def validar(d: dict) -> dict:
        pct = int(round(float(d["pct_ia"])))
        if not 0 <= pct <= 100:
            raise ValueError("pct_ia debe estar entre 0 y 100")
        return {"pct_ia": pct, "senales": [str(x).strip() for x in d.get("senales") or [] if str(x).strip()][:6],
                "frases": [str(x).strip() for x in d.get("frases") or [] if len(str(x).split()) >= 5][:5]}
    muestra = _muestra(texto)
    try:
        return ia._cacheado(["autoria-ia-v1", muestra], lambda: ia._preguntar(
            SISTEMA_ESTIMAR, f"Texto del trabajo:\n\n{muestra}", validar, intentos=2))
    except Exception:
        return None


# ---- Metadatos del archivo
def _iso(v: str | None) -> str | None:
    if not v:
        return None
    v = v.strip()
    m = re.match(r"D:(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?([Zz+\-])?(\d{2})?'?(\d{2})?", v)   # fecha de PDF
    try:
        if m:
            y, mo, d, h, mi, s = (int(x or (1 if i in (1, 2) else 0)) for i, x in enumerate(m.groups()[:6]))
            tz = timezone.utc
            if m.group(7) in ("+", "-") and m.group(8):
                delta = timedelta(hours=int(m.group(8)), minutes=int(m.group(9) or 0))
                tz = timezone(delta if m.group(7) == "+" else -delta)
            f = datetime(y, mo, d, h, mi, s, tzinfo=tz)
        else:
            f = datetime.fromisoformat(v.replace("Z", "+00:00"))
            f = f if f.tzinfo else f.replace(tzinfo=timezone.utc)
        return f.astimezone(LIMA).isoformat(timespec="minutes")
    except (ValueError, OverflowError):
        return None


def _tag(xml: str, nombre: str) -> str | None:
    m = re.search(rf"<(?:\w+:)?{nombre}\b[^>]*>([^<]*)</(?:\w+:)?{nombre}>", xml)
    return m.group(1).strip() if m and m.group(1).strip() else None


def _meta_docx(ruta: Path) -> dict:
    with zipfile.ZipFile(ruta) as z:
        leer = lambda n: z.read(n).decode("utf-8", "ignore") if n in z.namelist() else ""
        core, app, doc, ajustes = leer("docProps/core.xml"), leer("docProps/app.xml"), leer("word/document.xml"), leer("word/settings.xml")
        comentarios = leer("word/comments.xml").count("<w:comment ")
    m = {"tipo": "Word", "programa": " ".join(x for x in [_tag(app, "Application"), _tag(app, "AppVersion")] if x) or None,
         "autor": _tag(core, "creator"), "modificado_por": _tag(core, "lastModifiedBy"),
         "creado": _iso(_tag(core, "created")), "modificado": _iso(_tag(core, "modified")),
         "plantilla": _tag(app, "Template"), "empresa": _tag(app, "Company"), "comentarios": comentarios,
         "cambios_marcados": len(re.findall(r"<w:(?:ins|del) ", doc))}
    for campo, tag in (("tiempo_edicion_min", "TotalTime"), ("guardados", "revision"), ("palabras_word", "Words"), ("paginas", "Pages")):
        v = _tag(app if tag != "revision" else core, tag)
        m[campo] = int(v) if v and v.isdigit() else None
    # Sesiones de edición: Word marca cada sesión con un «rsid»; se mide cuánto texto quedó en cada una
    m["sesiones"] = len(set(re.findall(r'<w:rsid w:val="([0-9A-Fa-f]+)"', ajustes))) or None
    por_sesion: dict[str, int] = {}
    for p in re.finditer(r"<w:p\b([^>]*)>(.*?)</w:p>", doc, re.S):
        rp = re.search(r'w:rsidR="([0-9A-Fa-f]+)"', p.group(1))
        for r in re.finditer(r"<w:r\b([^>]*)>(.*?)</w:r>", p.group(2), re.S):
            rr = re.search(r'w:rsidR="([0-9A-Fa-f]+)"', r.group(1))
            clave = (rr or rp).group(1) if (rr or rp) else None
            largo = sum(len(t) for t in re.findall(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>", r.group(2)))
            if clave and largo:
                por_sesion[clave] = por_sesion.get(clave, 0) + largo
    total = sum(por_sesion.values())
    m["sesiones_con_texto"] = len(por_sesion) or None
    m["max_sesion_pct"] = round(100 * max(por_sesion.values()) / total) if total else None
    return m


def _meta_pdf(ruta: Path) -> dict:
    try:
        import pymupdf as fitz
    except ImportError:
        import fitz
    with fitz.open(ruta) as d:
        md, paginas = d.metadata or {}, d.page_count
    return {"tipo": "PDF", "programa": " · ".join(x for x in [md.get("creator"), md.get("producer")] if x) or None,
            "autor": md.get("author") or None, "creado": _iso(md.get("creationDate")), "modificado": _iso(md.get("modDate")),
            "paginas": paginas}


def metadatos(ruta: Path | None) -> dict:
    if not ruta or not ruta.exists():
        return {"error": "no se encontró el archivo original"}
    try:
        if ruta.suffix.lower() == ".docx":
            return _meta_docx(ruta)
        if ruta.suffix.lower() == ".pdf":
            return _meta_pdf(ruta)
    except Exception as e:
        return {"error": f"no se pudieron leer los metadatos ({str(e)[:120]})"}
    return {}


def _minutos(a: str | None, b: str | None) -> float | None:
    try:
        return (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds() / 60
    except (TypeError, ValueError):
        return None


# Alertas a partir de los metadatos: (gravedad fuerte / media / info, texto)
def alertas_metadatos(m: dict, palabras: int, otros: list[dict]) -> list[dict]:
    a = []
    agregar = lambda g, t: a.append({"gravedad": g, "texto": t})
    if m.get("error"):
        return a
    prog = (m.get("programa") or "").lower()
    if m.get("tipo") == "Word":
        t = m.get("tiempo_edicion_min")
        if t is not None and palabras >= 300:
            if t <= 0:
                agregar("media", f"Tiempo de edición registrado: 0 minutos para {palabras} palabras. El texto no se escribió en este "
                                 "archivo: se pegó o el archivo se generó con otro programa.")
            elif palabras / t > 40:
                agregar("fuerte", f"{palabras} palabras en {t} min de edición ({round(palabras / t)} palabras/min). Escribiendo a mano "
                                  "se logra 15–40 palabras/min: casi todo el texto se pegó desde otra fuente (otro documento, "
                                  "otra app o una IA).")
            elif palabras / t > 25:
                agregar("media", f"{palabras} palabras en {t} min de edición ({round(palabras / t)} palabras/min): ritmo alto para "
                                 "escribir y pensar a la vez.")
        pag = m.get("paginas") or 0
        if t is not None and pag >= 4 and palabras < 300:
            if t <= 1 or pag / max(t, 1) > 2:
                agregar("media" if pag < 8 else "fuerte",
                        f"{pag} páginas armadas en {t} min de edición, casi sin texto: el contenido (capturas o imágenes) se "
                        "pegó de una vez desde otro archivo. Pide el archivo de trabajo o que muestre cómo obtuvo las capturas.")
        g = m.get("guardados")
        if g is not None and g <= 2 and palabras >= 800:
            agregar("media", f"Solo {g} guardado(s) para un trabajo de {palabras} palabras.")
        if m.get("max_sesion_pct") and m["max_sesion_pct"] >= 85 and palabras >= 500 and (m.get("sesiones_con_texto") or 0) <= 3:
            agregar("media", f"El {m['max_sesion_pct']} % del texto se escribió o pegó en una sola sesión de edición.")
        if m.get("tiempo_edicion_min") is None and m.get("sesiones") is None:
            agregar("info", "El archivo no trae historial de edición de Word (se exportó desde otro programa, como Google Docs, "
                            "o se generó automáticamente).")
        if any(x in prog for x in ("python-docx", "docx4j", "aspose", "pandoc", "openxml", "phpword", "docx.js")):
            agregar("media", f"El Word fue generado por un programa ({m['programa']}), no editado por una persona.")
        if m.get("cambios_marcados"):
            agregar("info", f"Tiene {m['cambios_marcados']} cambio(s) con control de cambios.")
    else:
        agregar("info", "Un PDF no guarda tiempo de edición ni guardados: para ver ese historial pide el Word original.")
        if any(x in prog for x in ("skia", "chrom", "mozilla", "webkit")):
            agregar("info", f"PDF impreso desde un navegador ({m['programa']}): pudo venir de Google Docs, una página web o un chat.")
    span = _minutos(m.get("creado"), m.get("modificado"))
    if span is not None and 0 <= span < 30 and palabras >= 1000:
        agregar("media", f"Se creó y se terminó en {max(1, round(span))} min ({palabras} palabras).")
    if m.get("autor") and m.get("modificado_por") and m["autor"].strip().lower() != m["modificado_por"].strip().lower():
        agregar("info", f"Creado por «{m['autor']}» y modificado por «{m['modificado_por']}»: el archivo empezó en otra cuenta o computadora.")
    # El mismo archivo de origen en otro trabajo de la misma tarea (si son varios, es una plantilla del curso)
    iguales = [o["estudiante"] for o in otros if m.get("creado") and (o.get("metadatos") or {}).get("creado") == m["creado"]
               and ((o.get("metadatos") or {}).get("autor") or "") == (m.get("autor") or "")]
    if len(iguales) == 1:
        agregar("fuerte", f"Mismo archivo de origen que el trabajo de {iguales[0]} (misma fecha de creación"
                          f"{' y mismo autor «' + m['autor'] + '»' if m.get('autor') else ''}).")
    elif iguales:
        agregar("info", f"{len(iguales) + 1} trabajos parten del mismo archivo (probablemente una plantilla del curso).")
    return a


# ---- Todo junto
def analizar(doc, ruta: Path | None, otros: list[dict] | None = None) -> dict:
    texto = texto_prosa(doc)
    palabras = len(re.findall(r"\w+", texto))
    res = {"palabras": palabras, "fecha": datetime.now(LIMA).isoformat(timespec="minutes")}
    pausados = _pausas()
    nombres = [n for n in detectores_configurados() if n not in pausados]
    if len(texto) >= MIN_CARACTERES and nombres:
        fns = {n: fn for n, _, fn in DETECTORES}
        with ThreadPoolExecutor(max_workers=len(nombres)) as ex:
            res["detectores"] = [d for d in ex.map(lambda n: _consultar(n, fns[n], texto), nombres) if not d.get("pausado")]
    else:
        res["detectores"] = []
        if nombres:
            res["aviso"] = f"Texto muy corto para los detectores ({len(texto)} caracteres; mínimo {MIN_CARACTERES})."
    res["estilo"] = estilo_local(texto)
    ok = [d for d in res["detectores"] if "pct_ia" in d]
    if ok:
        res["pct_ia"] = round(sum(d["pct_ia"] for d in ok) / len(ok))
        res["fuente"] = "Promedio de " + " y ".join(d["nombre"] for d in ok)
    elif len(texto) >= MIN_CARACTERES and (est_ia := estimacion_ia(texto)):
        # Alternativa gratuita: sin detectores disponibles, la IA del sistema + el análisis de estilo
        res["ia_estimacion"] = est_ia
        partes = [est_ia["pct_ia"]] + ([res["estilo"]["pct_ia"]] if res["estilo"]["pct_ia"] is not None else [])
        res["pct_ia"] = round(est_ia["pct_ia"] * 0.6 + partes[-1] * 0.4) if len(partes) == 2 else est_ia["pct_ia"]
        res["fuente"] = "Estimación gratuita: IA del sistema y análisis de estilo"
    elif res["estilo"]["pct_ia"] is not None:
        res["pct_ia"] = res["estilo"]["pct_ia"]
        res["fuente"] = "Estimación gratuita por análisis de estilo"
    else:
        res["pct_ia"], res["fuente"] = None, "Texto insuficiente para estimar"
    # Oraciones más sospechosas según los detectores
    peor: dict[str, float] = {}
    for d in ok:
        for o, p in d.pop("oraciones", []):
            o = o.strip()
            if len(o.split()) >= 6:
                peor[o] = max(peor.get(o, 0), p)
    res["oraciones"] = [{"texto": o[:300], "pct": round(p * 100)} for o, p in sorted(peor.items(), key=lambda x: -x[1])[:5] if p >= 0.5]
    if not res["oraciones"] and res.get("ia_estimacion"):
        res["oraciones"] = [{"texto": f[:300], "pct": None} for f in res["ia_estimacion"]["frases"]]
    for d in res["detectores"]:
        d.pop("oraciones", None)
    res["metadatos"] = metadatos(ruta)
    pal_meta = res["metadatos"].get("palabras_word") or palabras
    res["alertas"] = alertas_metadatos(res["metadatos"], pal_meta, otros or [])
    fuertes = sum(1 for a in res["alertas"] if a["gravedad"] == "fuerte")
    medias = sum(1 for a in res["alertas"] if a["gravedad"] == "media")
    pct = res["pct_ia"] if res["pct_ia"] is not None else 0
    if res["pct_ia"] is None:     # sin texto: no hay % de IA; el nivel depende solo de las alertas del archivo
        res["nivel"] = "alto" if fuertes else "medio" if medias else "sin_texto"
        return res
    res["nivel"] = ("alto" if pct >= 70 or (fuertes and pct >= 40) or fuertes >= 2 else
                    "medio" if pct >= 40 or fuertes or medias >= 2 else "bajo")
    return res


def resumen(res: dict) -> str:
    partes = []
    if res.get("pct_ia") is not None:
        det = ", ".join(f"{d['nombre']} {d['pct_ia']} %" if "pct_ia" in d else f"{d['nombre']}: {d['error']}" for d in res["detectores"])
        partes.append(f"IA detectada: {res['pct_ia']} %" + (f" ({det})" if det else " (estimación gratuita)"))
    m = res.get("metadatos") or {}
    if m.get("tiempo_edicion_min") is not None:
        partes.append(f"edición: {m['tiempo_edicion_min']} min, {m.get('guardados') or 0} guardado(s)")
    alertas = [a["texto"] for a in res.get("alertas", []) if a["gravedad"] != "info"]
    if alertas:
        partes.append(alertas[0])
    return " · ".join(partes) or "Sin datos suficientes"
