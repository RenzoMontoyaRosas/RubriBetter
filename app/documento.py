# Lectura completa de PDF y Word para la IA: texto, tablas «a | b» y solo las zonas visuales útiles
import base64
import contextlib
import hashlib
import html
import io
import os
import re
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

MAX_PX = int(os.getenv("IA_MAX_PX", "1280"))   # lado mayor de cada imagen enviada (px)
DPI_MAX = 150                                  # no se renderiza a más resolución que esto
MIN_IMAGEN = (60, 40)                          # puntos: una imagen más chica es un ícono
MIN_DIBUJO = (120, 80)                         # puntos: un gráfico dibujado más chico se ignora
BLOQUE_WORD = 3500                             # caracteres por bloque en Word (no tiene páginas)
TIPOS_GRAFICO = {"bar": "barras", "line": "líneas", "pie": "circular", "pie3D": "circular", "doughnut": "anillo",
                 "area": "área", "scatter": "dispersión", "radar": "radar", "bar3D": "barras", "line3D": "líneas"}


class FaltaPyMuPDF(Exception):
    pass


@dataclass
class Documento:
    bloques: list = field(default_factory=list)    # [(etiqueta, texto)] → "Página 3", "Parte 2"
    imagenes: list = field(default_factory=list)   # [{"n", "pagina", "url"}] solo zonas con imágenes/gráficos
    paginas: int | None = None
    omitidas: int = 0                              # logos repetidos, duplicadas, formatos no legibles

    @property
    def texto(self) -> str:
        return "\n\n".join(f"--- {e} ---\n{t}" for e, t in self.bloques if t.strip())


# Respaldo cuando no se puede abrir el archivo: el texto que se guardó al subirlo
def desde_texto(texto: str) -> Documento:
    return Documento([("Documento", texto or "")])


def leer(ruta: Path, con_imagenes: bool) -> Documento:
    ext = ruta.suffix.lower()
    if ext == ".pdf":
        return _leer_pdf(ruta, con_imagenes)
    if ext == ".docx":
        return _leer_docx(ruta, con_imagenes)
    raise ValueError("Formato no soportado: sube un PDF o un Word (.docx).")


# ---- Utilidades
def _fitz():
    try:
        import pymupdf as fitz
    except ImportError:
        try:
            import fitz  # versiones antiguas de PyMuPDF
        except ImportError as e:
            raise FaltaPyMuPDF("Falta instalar PyMuPDF: ejecuta  python -m pip install pymupdf") from e
    return fitz


def _jpeg(pix) -> str:
    try:
        datos = pix.tobytes("jpeg", jpg_quality=80)
    except TypeError:            # PyMuPDF antiguo
        datos = pix.tobytes("jpeg")
    return "data:image/jpeg;base64," + base64.b64encode(datos).decode()


def _celda(x) -> str:
    return re.sub(r"\s+", " ", str(x or "")).strip()


# ¿La fracción de r que cae dentro de t supera «minimo»?
def _dentro(r, t, minimo: float = 0.5) -> bool:
    area = abs(r)
    return (abs(r & t) / area >= minimo) if area else r.intersects(t)


# ---- PDF
# [(rect, filas)] de las tablas con líneas de la página
def _tablas_pdf(fitz, pag) -> list:
    if not hasattr(pag, "find_tables"):
        return []
    try:
        if hasattr(pag, "get_cdrawings") and not pag.get_cdrawings():
            return []                                  # sin líneas no hay tablas detectables (y es más rápido)
        with contextlib.redirect_stdout(io.StringIO()):   # PyMuPDF imprime una sugerencia: se silencia
            encontradas = pag.find_tables().tables
        palabras = pag.get_text("words") if encontradas else []
        salida = []
        for t in encontradas:
            filas = [" | ".join(_texto_celda(c, palabras) for c in fila.cells) for fila in t.rows]
            filas = [f for f in filas if f.strip(" |")]
            if len(filas) >= 2:
                salida.append((fitz.Rect(t.bbox), filas))
        return salida
    except Exception:
        return []


# Texto de una celda armado con las palabras de la página (t.extract() pega palabras en algunos PDF)
def _texto_celda(rect, palabras) -> str:
    if not rect:
        return ""                                      # celda combinada
    x0, y0, x1, y1 = rect
    dentro = [w for w in palabras if x0 <= (w[0] + w[2]) / 2 <= x1 and y0 <= (w[1] + w[3]) / 2 <= y1]
    return _celda(" ".join(w[4] for w in sorted(dentro, key=lambda w: (w[5], w[6], w[7]))))


# Texto de la página con las tablas y las marcas de imagen en su lugar: insertos = [(y0, texto)]
def _texto_pagina(fitz, pag, zonas_tabla, insertos=()) -> str:
    lineas = []
    for b in pag.get_text("blocks", sort=True):
        if b[6] != 0:                                  # 0 = bloque de texto
            continue
        if any(_dentro(fitz.Rect(b[:4]), t) for t in zonas_tabla):
            continue                                   # ese texto ya va dentro de la tabla
        if b[4].strip():
            lineas.append((b[1], b[4].strip()))
    pendientes, salida, i = sorted(insertos, key=lambda x: x[0]), [], 0
    for y, texto in lineas:
        while i < len(pendientes) and pendientes[i][0] <= y:
            salida.append(pendientes[i][1])
            i += 1
        salida.append(texto)
    salida += [p[1] for p in pendientes[i:]]
    return "\n".join(salida)


# Zonas visuales de la página: [(tipo, clave para detectar repetidos, rect)]
def _candidatos(fitz, pag, zonas_tabla) -> list:
    cands = []
    try:
        for info in pag.get_image_info(hashes=True):
            r = fitz.Rect(info["bbox"]) & pag.rect
            if r.is_empty or r.width < MIN_IMAGEN[0] or r.height < MIN_IMAGEN[1]:
                continue
            dig = info.get("digest")
            cands.append(("img", dig.hex() if isinstance(dig, bytes) else f"x{info.get('xref')}", r))
    except Exception:
        pass
    if hasattr(pag, "cluster_drawings"):              # gráficos y diagramas dibujados (vectoriales)
        try:
            trazos = pag.get_drawings()
            for r in pag.cluster_drawings(drawings=trazos):
                r = fitz.Rect(r) & pag.rect
                if r.is_empty or r.width < MIN_DIBUJO[0] or r.height < MIN_DIBUJO[1]:
                    continue
                if any(_dentro(r, t, 0.6) for t in zonas_tabla):
                    continue                           # es una tabla: ya va como texto
                items = [it for d in trazos if fitz.Rect(d["rect"]).intersects(r) for it in d.get("items", [])]
                lineas = sum(1 for it in items if it[0] in ("l", "c", "qu"))
                if lineas < 4 and len(items) < 15:
                    continue                           # marcos, fondos de color, resaltados, subrayados
                # «repetido» = misma geometría (no solo misma posición), para no perder gráficos distintos
                forma = re.sub(r"\d+\.\d+", lambda m: str(round(float(m.group()))), repr(items))
                cands.append(("dib", "d" + hashlib.md5(forma.encode()).hexdigest(), r))
        except Exception:
            pass
    return cands


# Une zonas que se tocan; si cubren más del 60 % de la página, se envía la página completa
def _fusionar(fitz, rects: list, pagina) -> list:
    rs = [fitz.Rect(r) for r in rects]
    unido = True
    while unido:
        unido = False
        for i in range(len(rs)):
            for j in range(i + 1, len(rs)):
                if fitz.Rect(rs[i].x0 - 8, rs[i].y0 - 8, rs[i].x1 + 8, rs[i].y1 + 8).intersects(rs[j]):
                    rs[i] |= rs[j]
                    del rs[j]
                    unido = True
                    break
            if unido:
                break
    rs = [r & pagina for r in rs]
    if sum(abs(r) for r in rs) > 0.6 * abs(pagina):
        return [fitz.Rect(pagina)]
    return sorted(rs, key=lambda r: (r.y0, r.x0))


def _render(fitz, pag, r) -> str:
    zoom = max(min(DPI_MAX / 72, MAX_PX / max(r.width, r.height, 1)), 0.5)
    return _jpeg(pag.get_pixmap(matrix=fitz.Matrix(zoom, zoom), clip=r))


def _leer_pdf(ruta: Path, con_imagenes: bool) -> Documento:
    fitz = _fitz()
    doc = Documento()
    with fitz.open(str(ruta)) as pdf:
        doc.paginas = len(pdf)
        # 1.ª pasada: tablas y zonas visuales de cada página; se cuentan las que se repiten (logos, fondos)
        datos, veces = [], Counter()
        for pag in pdf:
            tablas = _tablas_pdf(fitz, pag)
            cands = _candidatos(fitz, pag, [t[0] for t in tablas]) if con_imagenes else []
            veces.update({clave for _, clave, _ in cands})
            datos.append((tablas, cands))
        repetida = (lambda clave: veces[clave] >= 3) if len(pdf) >= 3 else (lambda clave: False)
        # 2.ª pasada: texto + tablas de cada página y solo las zonas visuales que valen la pena
        vistos, n_tabla = set(), 0
        for num, (pag, (tablas, cands)) in enumerate(zip(pdf, datos), 1):
            insertos = []                              # tablas e imágenes, cada una en su lugar de la página
            for rect, filas in sorted(tablas, key=lambda t: (t[0].y0, t[0].x0)):
                n_tabla += 1
                insertos.append((rect.y0, f"[Tabla {n_tabla}]\n" + "\n".join(filas)))
            utiles = []
            for _, clave, r in cands:
                if repetida(clave):
                    doc.omitidas += 1
                else:
                    utiles.append(r)
            for r in _fusionar(fitz, utiles, pag.rect):
                url = _render(fitz, pag, r)
                huella = hashlib.md5(url.encode()).hexdigest()
                if huella in vistos:
                    doc.omitidas += 1
                    continue
                vistos.add(huella)
                n = len(doc.imagenes) + 1
                doc.imagenes.append({"n": n, "pagina": num, "url": url})
                insertos.append((r.y0, f"[Imagen {n}{' (página completa)' if r == pag.rect else ''}]"))
            doc.bloques.append((f"Página {num}", _texto_pagina(fitz, pag, [t[0] for t in tablas], insertos)))
    return doc


# ---- Word
def _texto_xml(x: str) -> str:
    salida = [m.group(1) if m.group(1) is not None else ("\t" if m.group(0) == "<w:tab/>" else "\n")
              for m in re.finditer(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>|<w:tab/>|<w:br\b[^>]*/>|</w:p>", x)]
    return html.unescape("".join(salida)).strip()


# Gráfico nativo de Word → texto con sus series y valores (no hace falta mandarlo como imagen)
def _grafico(xml: str) -> str:
    def valores(bloque):
        return [html.unescape(v) for v in re.findall(r"<c:v>([^<]*)</c:v>", bloque)]
    t = re.search(r"<c:title>.*?</c:title>", xml, re.S)
    titulo = html.unescape("".join(re.findall(r"<a:t>([^<]*)</a:t>", t.group(0)))) if t else ""
    tipo = re.search(r"<c:(\w+)Chart>", xml)
    lineas = []
    for ser in re.findall(r"<c:ser>.*?</c:ser>", xml, re.S):
        tx = re.search(r"<c:tx>.*?</c:tx>", ser, re.S)
        nombre = (valores(tx.group(0)) or ["Serie"])[0] if tx else "Serie"
        cat = re.search(r"<c:(cat|xVal)>.*?</c:\1>", ser, re.S)
        val = re.search(r"<c:(val|yVal)>.*?</c:\1>", ser, re.S)
        cs, vs = (valores(cat.group(0)) if cat else []), (valores(val.group(0)) if val else [])
        lineas.append(f"  {nombre}: " + (", ".join(f"{c}={v}" for c, v in zip(cs, vs)) if cs else ", ".join(vs)))
    nombre_tipo = TIPOS_GRAFICO.get(tipo.group(1), tipo.group(1)) if tipo else ""
    return (f"[Gráfico{' de ' + nombre_tipo if nombre_tipo else ''}: {titulo or 'sin título'}]\n" + "\n".join(lineas))[:3000]


# Imagen del Word → JPEG de máx. MAX_PX; None si es un ícono o formato no legible (emf/wmf)
def _imagen_word(datos: bytes, ext: str) -> str | None:
    if ext not in {"png", "jpg", "jpeg", "gif", "bmp", "tif", "tiff", "webp"}:
        return None
    fitz = _fitz()
    try:
        pix = fitz.Pixmap(datos)
        if pix.width < 100 or pix.height < 80:
            return None
        with fitz.open(stream=datos, filetype=ext) as d:
            pag = d[0]
            escala = min(pix.width / max(pag.rect.width, 1), MAX_PX / max(pag.rect.width, pag.rect.height, 1))
            return _jpeg(pag.get_pixmap(matrix=fitz.Matrix(escala, escala)))
    except Exception:
        return None


def _leer_docx(ruta: Path, con_imagenes: bool) -> Documento:
    doc = Documento()
    with zipfile.ZipFile(ruta) as z:
        nombres = set(z.namelist())
        xml = z.read("word/document.xml").decode("utf-8", "ignore")
        rels = {}
        if "word/_rels/document.xml.rels" in nombres:
            for el in re.findall(r"<Relationship\b[^>]*>", z.read("word/_rels/document.xml.rels").decode("utf-8", "ignore")):
                rid, destino = re.search(r'\bId="([^"]+)"', el), re.search(r'\bTarget="([^"]+)"', el)
                if rid and destino:
                    d = destino.group(1)
                    rels[rid.group(1)] = d.lstrip("/") if d.startswith("/") else "word/" + d
        bloque, vistos, n_tabla = [], set(), 0

        def cerrar():
            if bloque:
                doc.bloques.append((f"Parte {len(doc.bloques) + 1}", "\n".join(bloque)))
                bloque.clear()

        for m in re.finditer(r"<w:tbl[ >].*?</w:tbl>|<w:p[ >].*?</w:p>", xml, re.S):
            frag = m.group(0)
            if frag.startswith("<w:tbl"):
                filas = []
                for tr in re.findall(r"<w:tr[ >].*?</w:tr>", frag, re.S):
                    celdas = [_celda(_texto_xml(tc)) for tc in re.findall(r"<w:tc[ >].*?</w:tc>", tr, re.S)]
                    if any(celdas):
                        filas.append(" | ".join(celdas))
                n_tabla += 1
                partes = [f"[Tabla {n_tabla}]\n" + "\n".join(filas)] if filas else []
            else:
                partes = [_texto_xml(frag)]
            # imágenes y gráficos en el orden en que aparecen (los logos del encabezado no están aquí)
            for im in re.finditer(r'r:embed="([^"]+)"|<v:imagedata\b[^>]*?r:id="([^"]+)"|<c:chart\b[^>]*?r:id="([^"]+)"', frag):
                if im.group(3):
                    ruta_g = rels.get(im.group(3))
                    if ruta_g in nombres:
                        partes.append(_grafico(z.read(ruta_g).decode("utf-8", "ignore")))
                    continue
                ruta_i = rels.get(im.group(1) or im.group(2))
                if not con_imagenes or ruta_i not in nombres:
                    continue
                datos = z.read(ruta_i)
                huella = hashlib.md5(datos).hexdigest()
                if huella in vistos:
                    doc.omitidas += 1
                    continue
                vistos.add(huella)
                url = _imagen_word(datos, Path(ruta_i).suffix.lower().lstrip("."))
                if not url:
                    doc.omitidas += 1
                    continue
                n = len(doc.imagenes) + 1
                doc.imagenes.append({"n": n, "pagina": None, "url": url})
                partes.append(f"[Imagen {n}]")
            texto = "\n".join(p for p in partes if p.strip())
            if texto:
                bloque.append(texto)
                if sum(len(b) for b in bloque) >= BLOQUE_WORD:
                    cerrar()
        cerrar()
    return doc
