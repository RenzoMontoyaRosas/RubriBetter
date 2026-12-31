# Listado de notas en PDF o Word → plantilla Excel con el mismo diseño y filas de alumnos vacías
import io
import re
import statistics
import zipfile
from dataclasses import dataclass, field


@dataclass
class Celda:
    texto: str = ""
    fila: int = 0
    col: int = 0
    filas: int = 1          # rowspan
    cols: int = 1           # colspan
    fondo: str | None = None   # "RRGGBB"
    negrita: bool = False
    color: str | None = None
    alinear: str = "center"
    borde: bool = True


@dataclass
class Tabla:
    anchos: list = field(default_factory=list)      # ancho de cada columna en puntos (pt)
    altos: list = field(default_factory=list)       # alto de cada fila en pt (puede ir vacío)
    celdas: list = field(default_factory=list)
    arriba: list = field(default_factory=list)      # textos encima de la tabla (títulos)
    abajo: list = field(default_factory=list)       # textos debajo (pie, firmas)
    escala: float = 1.0                             # el PDF suele venir reducido al imprimir


def _hex(rgb) -> str:
    return "".join(f"{max(0, min(255, round(v * 255))):02X}" for v in rgb[:3])


def _num(t: str):
    t = (t or "").strip()
    if re.fullmatch(r"-?\d+([.,]\d+)?", t):
        return float(t.replace(",", "."))
    return None


# ---- PDF
# Tabla más grande del PDF con su estilo (fondos, negritas, alineación) y el texto de arriba/abajo
def desde_pdf(datos: bytes) -> Tabla:
    import pymupdf
    doc = pymupdf.open(stream=datos, filetype="pdf")
    mejor = None
    for pag in doc:
        for t in pag.find_tables().tables:
            if not mejor or t.row_count * t.col_count > mejor[1].row_count * mejor[1].col_count:
                mejor = (pag, t)
    if not mejor:
        raise ValueError("No se encontró ninguna tabla en el PDF (¿es una imagen escaneada?).")
    pag, t = mejor
    # bordes de columnas y filas a partir de las celdas
    xs = sorted({round(v, 1) for r in t.rows for c in r.cells if c for v in (c[0], c[2])})
    ys = sorted({round(v, 1) for r in t.rows for c in r.cells if c for v in (c[1], c[3])})
    xs = [x for i, x in enumerate(xs) if i == 0 or x - xs[i - 1] > 1.5]
    ys = [y for i, y in enumerate(ys) if i == 0 or y - ys[i - 1] > 1.5]
    col_de = lambda x: min(range(len(xs)), key=lambda i: abs(xs[i] - x))
    fila_de = lambda y: min(range(len(ys)), key=lambda i: abs(ys[i] - y))

    rellenos = []                                   # (rect, color) de fondos (no las líneas de borde)
    for d in pag.get_drawings():
        if not d.get("fill"):
            continue
        for it in d["items"]:
            if it[0] == "re" and it[1].width > 2 and it[1].height > 2:
                rellenos.append((it[1], _hex(d["fill"])))
    rellenos.sort(key=lambda x: x[0].width * x[0].height)   # del más chico al más grande
    bloques = pag.get_text("dict")["blocks"]
    spans = [s for b in bloques for l in b.get("lines", []) for s in l["spans"] if s["text"].strip()]
    tam = [s["size"] for s in spans if pymupdf.Rect(s["bbox"]).intersects(t.bbox)]
    escala = 10 / statistics.median(tam) if tam else 1.0

    tabla = Tabla(anchos=[(xs[i + 1] - xs[i]) * escala for i in range(len(xs) - 1)],
                  altos=[(ys[i + 1] - ys[i]) * escala for i in range(len(ys) - 1)], escala=escala)
    vistas = set()
    for r in t.rows:
        for c in r.cells:
            if not c or (clave := tuple(round(v, 1) for v in c)) in vistas:
                continue
            vistas.add(clave)
            rect = pymupdf.Rect(c)
            c0, c1, f0, f1 = col_de(c[0]), col_de(c[2]), fila_de(c[1]), fila_de(c[3])
            dentro = [s for s in spans if rect.contains(pymupdf.Point((s["bbox"][0] + s["bbox"][2]) / 2, (s["bbox"][1] + s["bbox"][3]) / 2))]
            texto = " ".join(s["text"].strip() for s in dentro).strip()
            centro = pymupdf.Point((c[0] + c[2]) / 2, (c[1] + c[3]) / 2)
            fondo = next((col for re_, col in rellenos if re_.contains(centro) and col != "FFFFFF"), None)
            alinear = "center"
            if dentro:
                x0, x1 = min(s["bbox"][0] for s in dentro), max(s["bbox"][2] for s in dentro)
                hueco_izq, hueco_der = x0 - c[0], c[2] - x1
                if abs(hueco_izq - hueco_der) > 0.25 * (c[2] - c[0]):
                    alinear = "left" if hueco_izq < hueco_der else "right"
            color = _hex([((dentro[0]["color"] >> k) & 255) / 255 for k in (16, 8, 0)]) if dentro else None
            tabla.celdas.append(Celda(texto, f0, c0, max(1, f1 - f0), max(1, c1 - c0), fondo,
                                      any(s["flags"] & 16 for s in dentro), None if color == "000000" else color, alinear))
    # texto fuera de la tabla, en la misma página
    for b in bloques:
        for l in b.get("lines", []):
            txt = " ".join(s["text"].strip() for s in l["spans"]).strip()
            if not txt:
                continue
            y = l["bbox"][1]
            if l["bbox"][3] <= t.bbox[1] + 1:
                tabla.arriba.append((y, txt, any(s["flags"] & 16 for s in l["spans"])))
            elif l["bbox"][1] >= t.bbox[3] - 1:
                tabla.abajo.append((y, txt, any(s["flags"] & 16 for s in l["spans"])))
    tabla.arriba.sort()
    tabla.abajo.sort()
    return tabla


# ---- Word
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _texto_w(el) -> str:
    partes = ["".join(t.text or "" for t in p.iter(f"{W}t")) for p in el.iter(f"{W}p")]
    return "\n".join(x for x in partes if x.strip()).strip()


def _negrita(el) -> bool:
    return any(b.get(f"{W}val") not in ("0", "false") for b in el.iter(f"{W}b"))


# Tabla con más filas del Word (anchos, combinadas, fondos, negritas) y los párrafos de arriba/abajo
def desde_docx(datos: bytes) -> Tabla:
    import xml.etree.ElementTree as ET
    with zipfile.ZipFile(io.BytesIO(datos)) as z:
        raiz = ET.fromstring(z.read("word/document.xml"))
    cuerpo = raiz.find(f"{W}body")
    tablas = [x for x in cuerpo if x.tag == f"{W}tbl"]
    if not tablas:
        raise ValueError("El Word no tiene ninguna tabla.")
    tbl = max(tablas, key=lambda x: len(x.findall(f"{W}tr")))
    idx = list(cuerpo).index(tbl)
    tabla = Tabla(anchos=[int(g.get(f"{W}w") or 1440) / 20 for g in tbl.iter(f"{W}gridCol")])
    abiertas = {}                                    # col → celda que sigue combinada hacia abajo (vMerge)
    for f, tr in enumerate(tbl.findall(f"{W}tr")):
        alto = tr.find(f"{W}trPr/{W}trHeight")
        tabla.altos.append(int(alto.get(f"{W}val")) / 20 if alto is not None and alto.get(f"{W}val") else 15)
        c = 0
        gb = tr.find(f"{W}trPr/{W}gridBefore")
        if gb is not None:
            c += int(gb.get(f"{W}val") or 0)
        for tc in tr.findall(f"{W}tc"):
            pr = tc.find(f"{W}tcPr")
            span = int((pr.find(f"{W}gridSpan").get(f"{W}val") if pr is not None and pr.find(f"{W}gridSpan") is not None else 1) or 1)
            vm = pr.find(f"{W}vMerge") if pr is not None else None
            if vm is not None and vm.get(f"{W}val") != "restart" and c in abiertas:
                abiertas[c].filas += 1
                c += span
                continue
            shd = pr.find(f"{W}shd") if pr is not None else None
            fondo = shd.get(f"{W}fill") if shd is not None else None
            fondo = fondo.upper() if fondo and re.fullmatch(r"[0-9A-Fa-f]{6}", fondo) and fondo.upper() != "FFFFFF" else None
            jc = tc.find(f".//{W}jc")
            alinear = {"left": "left", "start": "left", "right": "right", "end": "right"}.get(jc.get(f"{W}val") if jc is not None else "", "center")
            col = tc.find(f".//{W}color")
            color = col.get(f"{W}val") if col is not None and re.fullmatch(r"[0-9A-Fa-f]{6}", col.get(f"{W}val") or "") else None
            cel = Celda(_texto_w(tc), f, c, 1, span, fondo, _negrita(tc), None if (color or "").upper() == "000000" else color, alinear)
            tabla.celdas.append(cel)
            if vm is not None:
                abiertas[c] = cel
            else:
                abiertas.pop(c, None)
            c += span
    hijos = list(cuerpo)
    tabla.arriba = [(i, _texto_w(p), _negrita(p)) for i, p in enumerate(hijos[:idx]) if p.tag == f"{W}p" and _texto_w(p)]
    tabla.abajo = [(i, _texto_w(p), _negrita(p)) for i, p in enumerate(hijos[idx + 1:]) if p.tag == f"{W}p" and _texto_w(p)]
    return tabla


# ---- Excel
# La fila con más textos que no son números (CODIGO, Examen, …), entre las primeras 6
def _fila_encabezado(tabla: Tabla) -> int:
    por_fila = {}
    for c in tabla.celdas:
        if c.texto and _num(c.texto) is None:
            por_fila[c.fila] = por_fila.get(c.fila, 0) + 1
    candidatas = [f for f in por_fila if f < 6]
    return max(candidatas, key=lambda f: (por_fila[f], -f)) if candidatas else 0


# Arma el .xlsx: (bytes, info) con info = {encabezado, filas_alumnos, resaltadas, regla_resaltado}
def a_excel(tabla: Tabla, hoja: str = "Listado de notas") -> tuple[bytes, dict]:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = re.sub(r"[\[\]:*?/\\]", "", hoja)[:31] or "Listado de notas"
    ncols = len(tabla.anchos) or max((c.col + c.cols for c in tabla.celdas), default=1)
    lin = Side(style="thin", color="000000")
    caja = Border(left=lin, right=lin, top=lin, bottom=lin)

    # títulos encima de la tabla (centrados y combinados a lo ancho)
    r0 = 1
    for _, txt, neg in tabla.arriba[:8]:
        ws.cell(r0, 1, txt).font = Font(name="Calibri", size=11 if neg else 10, bold=neg)
        if ncols > 1:
            ws.merge_cells(start_row=r0, start_column=1, end_row=r0, end_column=ncols)
        ws.cell(r0, 1).alignment = Alignment(horizontal="center")
        r0 += 1
    if tabla.arriba:
        r0 += 1
    enc = _fila_encabezado(tabla)
    nfilas = max((c.fila + c.filas for c in tabla.celdas), default=0)
    datos = list(range(enc + 1, nfilas))
    # estilo «normal» de las filas de alumnos: el fondo más común (las filas resaltadas por sus datos no se copian)
    fondos = {}
    for c in tabla.celdas:
        if c.fila in datos:
            fondos[(c.col, c.fondo)] = fondos.get((c.col, c.fondo), 0) + 1
    normal = {}
    for (col, fondo), n in fondos.items():
        if n > normal.get(col, (None, -1))[1]:
            normal[col] = (fondo, n)
    resaltadas = sorted({c.fila - enc for c in tabla.celdas if c.fila in datos and c.fondo and c.fondo != normal.get(c.col, (None, 0))[0]})

    for c in tabla.celdas:
        r, k = r0 + c.fila, c.col + 1
        es_dato = c.fila in datos
        cel = ws.cell(r, k)
        if not es_dato:
            v = _num(c.texto)
            cel.value = v if v is not None else (c.texto or None)
        fondo = normal.get(c.col, (None, 0))[0] if es_dato else c.fondo
        cel.font = Font(name="Calibri", size=10, bold=c.negrita and not es_dato, color=(c.color if not es_dato else None))
        if fondo:
            cel.fill = PatternFill("solid", fgColor=fondo)
        cel.alignment = Alignment(horizontal=c.alinear, vertical="center", wrap_text=not es_dato)
        if c.borde:
            for rr in range(r, r + c.filas):
                for kk in range(k, k + c.cols):
                    ws.cell(rr, kk).border = caja
        if c.cols > 1 or c.filas > 1:
            ws.merge_cells(start_row=r, start_column=k, end_row=r + c.filas - 1, end_column=k + c.cols - 1)
    # filas resaltadas por sus datos (p. ej. «NSP» en rojo): se deduce la regla y se vuelve formato condicional
    regla = None
    if resaltadas:
        filas_res = {enc + k for k in resaltadas}
        for col in range(ncols):
            txt_res = {c.texto.strip() for c in tabla.celdas if c.fila in filas_res and c.col == col}
            txt_norm = {c.texto.strip() for c in tabla.celdas if c.fila in datos and c.fila not in filas_res and c.col == col}
            if len(txt_res) == 1 and (t := next(iter(txt_res))) and _num(t) is None and not any(_num(x) is None and x for x in txt_norm):
                color = next((c.fondo for c in tabla.celdas if c.fila in filas_res and c.fondo), "FF0000")
                regla = (col, t, color)
                break
    # mínimo 15 filas para alumnos, con el mismo estilo que la primera fila de datos
    if datos:
        primera = r0 + datos[0]
        for extra in range(len(datos), 15):
            rr = r0 + datos[0] + extra
            for k in range(1, ncols + 1):
                src, dst = ws.cell(primera, k), ws.cell(rr, k)
                dst.font, dst.border, dst.fill, dst.alignment = src.font.copy(), src.border.copy(), src.fill.copy(), src.alignment.copy()
    # columnas de texto largo en las filas de alumnos (nombres): a la izquierda y con ancho suficiente
    largos = {}
    for c in tabla.celdas:
        if c.fila in datos and c.texto and _num(c.texto) is None:
            largos[c.col] = max(largos.get(c.col, 0), len(c.texto))
    for i, w in enumerate(tabla.anchos):
        ancho = max(4, round(w / 5.3, 1))                                      # pt → ancho de Excel
        if largos.get(i, 0) > 8:                                             # nombres: al menos 30 de ancho
            ancho = max(ancho, min(45, max(30, round(largos[i] * 1.05, 1))))
            for f in datos or []:
                ws.cell(r0 + f, i + 1).alignment = Alignment(horizontal="left", vertical="center")
            for extra in range(len(datos), 15):
                ws.cell(r0 + datos[0] + extra, i + 1).alignment = Alignment(horizontal="left", vertical="center")
        ws.column_dimensions[get_column_letter(i + 1)].width = ancho
    for i, h in enumerate(tabla.altos):
        if h and (i <= enc):
            ws.row_dimensions[r0 + i].height = max(12, round(h, 1))
    # pie (firmas, observaciones) debajo de las filas de alumnos
    rp = r0 + (datos[0] if datos else nfilas) + max(15, len(datos)) + 1
    for _, txt, neg in tabla.abajo[:8]:
        ws.cell(rp, 1, txt).font = Font(name="Calibri", size=10, bold=neg)
        rp += 1
    if regla and datos:
        from openpyxl.formatting.rule import FormulaRule
        col, t, color = regla
        L, f1 = get_column_letter(col + 1), r0 + datos[0]
        ws.conditional_formatting.add(f"A{f1}:{get_column_letter(ncols)}{f1 + 400}", FormulaRule(
            formula=[f'AND($A{f1}<>"",OR(${L}{f1}="{t}",${L}{f1}=""))'], fill=PatternFill("solid", fgColor=color)))
    ws.freeze_panes = ws.cell(r0 + enc + 1, 2).coordinate
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue(), {"encabezado": r0 + enc, "filas_alumnos": max(15, len(datos)), "resaltadas": len(resaltadas),
                           "regla_resaltado": (f"{tabla.celdas and next((c.texto for c in tabla.celdas if c.fila == enc and c.col == regla[0]), '')}"
                                               f" = «{regla[1]}» o vacío") if regla else None}


# PDF o Word → (xlsx, info)
def convertir(nombre: str, datos: bytes) -> tuple[bytes, dict]:
    ext = nombre.lower().rsplit(".", 1)[-1]
    tabla = desde_pdf(datos) if ext == "pdf" else desde_docx(datos)
    if len(tabla.celdas) < 4:
        raise ValueError("La tabla del documento es muy pequeña: no parece un listado de notas.")
    return a_excel(tabla, re.sub(r"\.(pdf|docx)$", "", nombre, flags=re.I)[:31])
