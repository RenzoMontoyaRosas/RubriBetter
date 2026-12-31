# Rúbrica en Word (.docx, A4 horizontal) armada como ZIP con XML, sin librerías extra
import io
import zipfile
from datetime import datetime
from xml.sax.saxutils import escape

ANCHO_PAG, ALTO_PAG, MARGEN = 16838, 11906, 850          # A4 horizontal, en twips (1 cm = 567)
UTIL = ANCHO_PAG - 2 * MARGEN
COL_CRITERIO = 3600
COLOR_CAB, COLOR_SUAVE, COLOR_BORDE, COLOR_GRIS = "DCE0FA", "F3F4F8", "9AA1B3", "5A6070"


def _num(x) -> str:
    v = round(float(x), 2)
    return f"{v:g}".replace(".", ",")


def _run(texto: str, negrita=False, tam=None, color=None, cursiva=False) -> str:
    props = ("<w:b/>" if negrita else "") + ("<w:i/>" if cursiva else "") + \
            (f'<w:color w:val="{color}"/>' if color else "") + (f'<w:sz w:val="{tam}"/><w:szCs w:val="{tam}"/>' if tam else "")
    return f'<w:r>{f"<w:rPr>{props}</w:rPr>" if props else ""}<w:t xml:space="preserve">{escape(texto)}</w:t></w:r>'


# Párrafo; alinear: center / right / both (justificado) · sangria y colgante en twips
def _par(runs: str, alinear=None, antes=0, despues=60, mantener=False, sangria=0, colgante=0) -> str:
    ppr = ("<w:keepNext/>" if mantener else "") + f'<w:spacing w:before="{antes}" w:after="{despues}"/>' + \
          (f'<w:ind w:left="{sangria}"' + (f' w:hanging="{colgante}"' if colgante else "") + "/>" if sangria else "") + \
          (f'<w:jc w:val="{alinear}"/>' if alinear else "")
    return f"<w:p><w:pPr>{ppr}</w:pPr>{runs}</w:p>"


# Un párrafo por línea (Word no entiende \n dentro de un texto)
def _parrafos(texto: str, **kw) -> str:
    lineas = [l for l in str(texto or "").splitlines() if l.strip()] or [""]
    return "".join(_par(_run(l, **kw), despues=40) for l in lineas)


# Celda; vmerge: "inicio" (primera de una combinación vertical) o "sigue" (se une a la de arriba)
def _celda(contenido: str, ancho: int, fondo=None, span=1, centrar_v=False, vmerge=None) -> str:
    tcpr = f'<w:tcW w:w="{ancho}" w:type="dxa"/>' + (f'<w:gridSpan w:val="{span}"/>' if span > 1 else "") + \
           ({"inicio": '<w:vMerge w:val="restart"/>', "sigue": "<w:vMerge/>"}.get(vmerge, "")) + \
           (f'<w:shd w:val="clear" w:color="auto" w:fill="{fondo}"/>' if fondo else "") + \
           ('<w:vAlign w:val="center"/>' if centrar_v else "")
    return f"<w:tc><w:tcPr>{tcpr}</w:tcPr>{contenido}</w:tc>"


def _fila(celdas: str, cabecera=False) -> str:
    trpr = "<w:cantSplit/>" + ("<w:tblHeader/>" if cabecera else "")
    return f"<w:tr><w:trPr>{trpr}</w:trPr>{celdas}</w:tr>"


# Rúbrica → .docx: Criterio + niveles, cabecera repetida en cada página y filas sin partir
def rubrica_docx(titulo: str, rubrica: dict, curso: str = "", docente: str = "") -> bytes:
    maximo = float(rubrica.get("puntaje_max") or 20)
    crits = rubrica["criterios"]
    cab_niveles = crits[0]["niveles"] if crits else []
    n_niv = max(len(cab_niveles), 1)
    col_nivel = (UTIL - COL_CRITERIO) // n_niv
    col_crit = UTIL - col_nivel * n_niv                    # el resto va al criterio: las columnas suman exacto
    anchos = [col_crit] + [col_nivel] * n_niv

    filas = [_fila(_celda(_par(_run("Criterio", negrita=True, tam=20)), col_crit, centrar_v=True) + "".join(
        _celda(_par(_run(n["nombre"], negrita=True, tam=20), "center", despues=0) +
               _par(_run(f"{_num(float(n['proporcion']) * 100)} % del criterio", tam=16), "center", despues=0),
               col_nivel, centrar_v=True) for n in cab_niveles), cabecera=True)]
    for c in crits:
        peso = float(c["peso"])
        pts_crit = peso / 100 * maximo
        izq = _par(_run(c["nombre"], negrita=True, tam=20)) + \
            (_parrafos(c.get("descripcion"), tam=17) if c.get("descripcion") else "") + \
            _par(_run(f"Peso: {_num(peso)} % · {_num(pts_crit)} puntos", negrita=True, tam=17), antes=40, despues=0)
        celdas = _celda(izq, col_crit)
        for n in c["niveles"][:n_niv]:
            pts = pts_crit * float(n["proporcion"])
            celdas += _celda(_par(_run(f"{_num(pts)} {'punto' if pts == 1 else 'puntos'}", negrita=True, tam=19)) +
                             _parrafos(n.get("descriptor"), tam=18), col_nivel)
        celdas += "".join(_celda(_par(""), col_nivel) for _ in range(n_niv - len(c["niveles"][:n_niv])))
        filas.append(_fila(celdas))
    filas.append(_fila(_celda(_par(_run("Puntaje total", negrita=True, tam=20)), col_crit) +
                       _celda(_par(_run(f"{_num(maximo)} puntos", negrita=True, tam=20)), UTIL - col_crit, span=n_niv)))

    # Solo la tabla, en blanco y negro y sin fondos (Word exige un párrafo tras la tabla: va vacío)
    cuerpo = tabla(anchos, filas, borde_color="000000") + _par("", despues=0)
    sect = (f'<w:sectPr><w:pgSz w:w="{ANCHO_PAG}" w:h="{ALTO_PAG}" w:orient="landscape"/>'
            f'<w:pgMar w:top="{MARGEN}" w:right="{MARGEN}" w:bottom="{MARGEN}" w:left="{MARGEN}" '
            f'w:header="450" w:footer="450" w:gutter="0"/></w:sectPr>')
    return empaquetar(cuerpo, sect, "Rúbrica - " + titulo, docente)


W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


# Tabla con anchos fijos (la suma de anchos es el ancho total) y bordes simples
def tabla(anchos: list[int], filas: list[str], borde_color=COLOR_BORDE, margen_celda=(80, 110), centrar=False) -> str:
    borde = f'w:val="single" w:sz="6" w:space="0" w:color="{borde_color}"'
    v, h = margen_celda
    return (f'<w:tbl><w:tblPr><w:tblW w:w="{sum(anchos)}" w:type="dxa"/>{"<w:jc w:val=" + chr(34) + "center" + chr(34) + "/>" if centrar else ""}'
            f'<w:tblBorders><w:top {borde}/><w:left {borde}/><w:bottom {borde}/><w:right {borde}/>'
            f'<w:insideH {borde}/><w:insideV {borde}/></w:tblBorders><w:tblLayout w:type="fixed"/>'
            f'<w:tblCellMar><w:top w:w="{v}" w:type="dxa"/><w:left w:w="{h}" w:type="dxa"/>'
            f'<w:bottom w:w="{v}" w:type="dxa"/><w:right w:w="{h}" w:type="dxa"/></w:tblCellMar></w:tblPr>'
            f'<w:tblGrid>{"".join(f"<w:gridCol w:w={chr(34)}{a}{chr(34)}/>" for a in anchos)}</w:tblGrid>'
            f'{"".join(filas)}</w:tbl>')


# Arma el .docx (ZIP con las partes mínimas de Word) a partir del XML del cuerpo y de la sección
def empaquetar(cuerpo: str, sect: str, titulo: str, autor: str = "") -> bytes:
    documento = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document {W}><w:body>{cuerpo}{sect}</w:body></w:document>'
    estilos = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:styles {W}>'
               '<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="Calibri" w:cs="Calibri"/>'
               '<w:sz w:val="20"/><w:szCs w:val="20"/><w:lang w:val="es-PE"/></w:rPr></w:rPrDefault>'
               '<w:pPrDefault><w:pPr><w:spacing w:after="60" w:line="252" w:lineRule="auto"/></w:pPr></w:pPrDefault></w:docDefaults>'
               '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>'
               '<w:style w:type="table" w:default="1" w:styleId="TableNormal"><w:name w:val="Normal Table"/>'
               '<w:tblPr><w:tblInd w:w="0" w:type="dxa"/><w:tblCellMar><w:top w:w="0" w:type="dxa"/><w:left w:w="108" w:type="dxa"/>'
               '<w:bottom w:w="0" w:type="dxa"/><w:right w:w="108" w:type="dxa"/></w:tblCellMar></w:tblPr></w:style></w:styles>')
    ahora = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
    partes = {
        "[Content_Types].xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
            '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
            '</Types>',
        "_rels/.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
            '</Relationships>',
        "word/_rels/document.xml.rels": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
            '</Relationships>',
        "word/document.xml": documento,
        "word/styles.xml": estilos,
        "docProps/core.xml": '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            f'<dc:title>{escape(titulo)}</dc:title><dc:creator>{escape(autor or "Rúbricas con IA")}</dc:creator>'
            f'<dcterms:created xsi:type="dcterms:W3CDTF">{ahora}</dcterms:created>'
            f'<dcterms:modified xsi:type="dcterms:W3CDTF">{ahora}</dcterms:modified></cp:coreProperties>',
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for nombre, contenido in partes.items():
            z.writestr(nombre, contenido)
    return buf.getvalue()
