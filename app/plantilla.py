# Registro de notas con el Excel del docente: detecta sus columnas y lo llena con notas y fórmulas
import re
from copy import copy
from difflib import SequenceMatcher
from pathlib import Path

from . import ia

DATOS = {"numero": "N°", "codigo": "Código", "nombres": "Apellidos y nombres", "apellidos": "Apellidos",
         "solo_nombres": "Nombres"}
RESULTADOS = {"ponderado": "Promedio ponderado", "final": "Nota final", "condicion": "Condición"}
TEXTO_PERMITIDO = {"numero", "codigo", "nombres", "apellidos", "solo_nombres", "condicion"}
PIE = ("promedio", "firma", "total", "aprobado", "desaprobado", "docente", "fecha", "observ", "resumen", "maxim", "minim",
       "leyenda", "nota:", "estadist")


def _n(x) -> str:
    return re.sub(r"\s+", " ", ia._norm(str(x or ""))).strip()


def _txt(v) -> str:
    return "" if v is None else str(v).strip()


def _carta(col: int) -> str:
    from openpyxl.utils import get_column_letter
    return get_column_letter(col)


def _parecido(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio() if a and b else 0.0


def _evaluaciones(reg: dict):
    for co in reg["componentes"]:
        for i, e in enumerate(co["evaluaciones"], 1):
            yield co, i, e


# ---- Detección
def _puntaje_fila(ws, r: int, reg: dict) -> int:
    claves = ("codigo", "apellido", "nombre", "alumno", "estudiante", "practica", "examen", "parcial", "cuestionario",
              "participacion", "exposicion", "promedio", "nota", "condicion", "laboratorio", "proyecto", "tarea")
    nombres_reg = {_n(e["nombre"]) for _, _, e in _evaluaciones(reg)} | {_n(c["nombre"]) for c in reg["componentes"]}
    p = 0
    for c in range(1, min(ws.max_column, 80) + 1):
        t = _n(ws.cell(r, c).value)
        if t and not t.replace(".", "").isdigit():
            p += 2 if any(k in t for k in claves) or t in nombres_reg else 0
    return p


# Texto de la fila de arriba (grupos como «PRÁCTICAS (20 %)»), extendido sobre sus celdas combinadas
def _grupo_por_columna(ws, r: int) -> dict:
    grupos = {}
    if r < 1:
        return grupos
    for c in range(1, ws.max_column + 1):
        t = _txt(ws.cell(r, c).value)
        if t and not t.startswith("=") and not re.fullmatch(r"[\d.,%\s]+", t):      # una fila de pesos (0.5, 20 %) no es grupo
            grupos[c] = t
    for mr in ws.merged_cells.ranges:
        if mr.min_row <= r <= mr.max_row:
            t = _txt(ws.cell(mr.min_row, mr.min_col).value)
            for c in range(mr.min_col, mr.max_col + 1):
                if t:
                    grupos[c] = t
    return grupos


def sugerir(encabezado: str, grupo: str, reg: dict) -> str:
    t, g = _n(encabezado), _n(re.sub(r"\(.*?\)|\d+\s*%", "", grupo or ""))
    if t in ("n", "no", "nro", "num", "numero", "#", "item", "orden", "n o"):
        return "numero"
    if "codigo" in t or t in ("cod", "cui", "cod."):
        return "codigo"
    if ("apellido" in t and "nombre" in t) or t in ("alumno", "alumnos", "estudiante", "estudiantes", "nombre completo") \
            or "estudiante" in t or "alumno" in t:
        return "nombres"
    if "apellido" in t:
        return "apellidos"
    if t in ("nombre", "nombres"):
        return "solo_nombres"
    if any(k in t for k in ("condicion", "situacion", "observacion")) or t == "estado":
        return "condicion"
    if "ponderado" in t or t in ("promedio final", "prom final", "pf", "promedio general", "prom. final", "prom general"):
        return "ponderado"
    if t in ("nota final", "nf", "final", "nota") and not any(_parecido(g, _n(co["nombre"])) > 0.6 for co in reg["componentes"]):
        return "final"
    if t.startswith("nota ") and any(k in t for k in ("fase", "final", "definitiva", "semestre", "unidad", "periodo")):
        return "final"                                    # «Nota I Fase», «Nota definitiva»
    for co in reg["componentes"]:                         # «Trabajos» = promedio de las tareas del componente Trabajos
        if t == _n(co["nombre"]) and len(co["evaluaciones"]) > 1:
            return f"prom:{co['id']}"
    if t.startswith("prom") or t in ("pp", "pr"):
        resto = re.sub(r"^prom(edio)?\.?\s*(de\s+)?", "", t)
        mejor = max(reg["componentes"], key=lambda co: max(_parecido(resto, _n(co["nombre"])), _parecido(g, _n(co["nombre"]))), default=None)
        if mejor and max(_parecido(resto, _n(mejor["nombre"])), _parecido(g, _n(mejor["nombre"]))) > 0.55:
            return f"prom:{mejor['id']}"
    if t in ("promedio", "prom", "prom.") and not g:      # «Promedio» suelto, sin grupo encima = promedio general
        return "ponderado"
    return ""


def _puntaje_eval(encabezado: str, grupo: str, co: dict, i: int, e: dict) -> float:
    t, g = _n(encabezado), _n(re.sub(r"\(.*?\)|\d+\s*%", "", grupo or ""))
    ne, nc = _n(e["nombre"]), _n(co["nombre"])
    s = max(_parecido(t, ne), _parecido(f"{g} {t}".strip(), f"{nc} {ne}"))
    if t == ne:
        s = 1.0
    tc = t.replace(".", "").replace(" ", "")
    siglas = "".join(w[0] for w in ne.split() if w and not w.isdigit()) + "".join(w for w in ne.split() if w.isdigit())
    if tc and tc == siglas and len(tc) >= 2:              # «EP» = Examen parcial, «C1» = Cuestionario 1
        s = max(s, 0.85)
    if len(tc) >= 3 and ne.replace(" ", "").startswith(tc):   # «Part.» = Participación
        s = max(s, 0.8)
    m = re.fullmatch(r"([a-z]*)\.?\s*(\d+)", t)          # «P1», «Práctica 2», «2» bajo el grupo «Prácticas»
    if m and int(m.group(2)) == i:
        pref = m.group(1)
        if g:                                             # con grupo encima, el grupo decide el componente
            if _parecido(g, nc) >= 0.7 or nc.startswith(g[:5]):
                s = max(s, 0.92)
        elif pref and nc.startswith(pref):
            s = max(s, 0.88)
    if g:                                                 # desempate: coincide con el grupo de arriba
        s += 0.05 * _parecido(g, nc)
    return s


def detectar(ruta: Path, reg: dict, hoja: str | None = None, fila_encabezado: int | None = None) -> dict:
    from openpyxl import load_workbook
    wb = load_workbook(ruta)
    ws = wb[hoja] if hoja in wb.sheetnames else wb.active
    if not fila_encabezado:
        filas = range(1, min(ws.max_row, 40) + 1)
        fila_encabezado = max(filas, key=lambda r: (_puntaje_fila(ws, r, reg), -r), default=1)
        # encabezado en dos filas: grupos combinados arriba y sub-encabezados (P1, P2, PROM…) abajo
        r0 = fila_encabezado
        bajo_grupo = sum(1 for mr in ws.merged_cells.ranges
                         if mr.min_row == mr.max_row == r0 and mr.max_col > mr.min_col
                         for c in range(mr.min_col, mr.max_col + 1) if _txt(ws.cell(r0 + 1, c).value))
        if bajo_grupo >= 2 or _puntaje_fila(ws, r0 + 1, reg) >= 4:
            fila_encabezado = r0 + 1
    r = fila_encabezado
    grupos = _grupo_por_columna(ws, r - 1)
    columnas = []
    verticales = {}                                       # encabezados combinados hacia abajo (p. ej. «Código» en 2 filas)
    for mr in ws.merged_cells.ranges:
        if mr.min_row < r <= mr.max_row:
            for c in range(mr.min_col, mr.max_col + 1):
                verticales[c] = _txt(ws.cell(mr.min_row, mr.min_col).value)
    for c in range(1, ws.max_column + 1):
        enc, gr = _txt(ws.cell(r, c).value) or verticales.get(c, ""), grupos.get(c, "")
        if enc.startswith("="):
            enc = ""
        if enc:
            columnas.append({"col": _carta(c), "n": c, "encabezado": enc, "grupo": "" if gr == enc else gr, "uso": ""})
    # sugerencias: datos y resultados primero, luego evaluaciones (asignación única, de mejor a peor parecido)
    for col in columnas:
        col["uso"] = sugerir(col["encabezado"], col["grupo"], reg)
    usados = {c["uso"] for c in columnas if c["uso"]}
    candidatos = sorted(((_puntaje_eval(col["encabezado"], col["grupo"], co, i, e), k, e["id"])
                         for k, col in enumerate(columnas) if not col["uso"]
                         for co, i, e in _evaluaciones(reg)), reverse=True)
    for puntaje, k, eid in candidatos:
        if puntaje < 0.62:
            break
        if not columnas[k]["uso"] and f"eval:{eid}" not in usados:
            columnas[k]["uso"] = f"eval:{eid}"
            usados.add(f"eval:{eid}")
    # repetidos de datos/resultados: se queda el primero
    vistos = set()
    for col in columnas:
        if col["uso"] and not col["uso"].startswith("eval:"):
            if col["uso"] in vistos:
                col["uso"] = ""
            vistos.add(col["uso"])
    inicio = r + 1
    while inicio <= min(ws.max_row, r + 3):              # se saltan filas de pesos («20 %») o subtítulos
        vals = [_txt(ws.cell(inicio, c["n"]).value) for c in columnas]
        textos = [v for v in vals if v and not v.startswith("=") and not re.fullmatch(r"[\d.,]+", v)]
        if any("%" in v or "peso" in _n(v) for v in vals) or len(textos) >= 3:
            inicio += 1
        else:
            break
    for col in columnas:                                  # columnas con fórmula propia en la 1.ª fila de alumnos
        v = ws.cell(inicio, col["n"]).value
        col["formula"] = isinstance(v, str) and v.startswith("=")
    cfg = {"hojas": wb.sheetnames, "hoja": ws.title, "fila_encabezado": r, "fila_inicio": inicio,
           "columnas": [{k: c[k] for k in ("col", "encabezado", "grupo", "uso", "formula")} for c in columnas]}
    cfg["capacidad"] = capacidad(ws, cfg)[0]
    return cfg


# (filas disponibles para alumnos, fila donde empieza el pie); None = sin pie, espacio ilimitado
def capacidad(ws, cfg: dict) -> tuple[int | None, int | None]:
    usos = {c["col"]: c["uso"] for c in cfg["columnas"]}
    nombre_col = next((c for c, u in usos.items() if u in ("nombres", "apellidos")), None) or \
        next((c for c, u in usos.items() if u == "codigo"), None)
    for r in range(cfg["fila_inicio"], min(ws.max_row, cfg["fila_inicio"] + 600) + 1):
        for cel in ws[r]:
            v = cel.value
            if not isinstance(v, str) or not v.strip() or v.startswith("="):
                continue
            uso = usos.get(cel.column_letter, "")
            if uso not in TEXTO_PERMITIDO or (cel.column_letter == nombre_col and any(k in _n(v) for k in PIE)):
                return r - cfg["fila_inicio"], r
    return None, None


# ---- Llenado
def _partir_nombre(nombres: str) -> tuple[str, str]:
    if "," in nombres:
        a, n = nombres.split(",", 1)
        return a.strip(), n.strip()
    p = nombres.split()
    return (" ".join(p[:2]), " ".join(p[2:])) if len(p) >= 3 else (p[0] if p else "", " ".join(p[1:]))


def avisos(reg: dict, cfg: dict) -> list[str]:
    usos = [c["uso"] for c in cfg["columnas"] if c["uso"]]
    salida = []
    if not any(u in ("nombres", "apellidos", "codigo") for u in usos):
        salida.append("Falta indicar la columna de los alumnos (código, o apellidos y nombres).")
    for co in reg["componentes"]:
        sin = [e["nombre"] for e in co["evaluaciones"] if f"eval:{e['id']}" not in usos]
        if sin and len(sin) == len(co["evaluaciones"]):
            salida.append(f"«{co['nombre']}» no tiene columnas de cada nota en tu Excel: sus notas van en la hoja oculta "
                          f"«Cálculos registro» y sí cuentan en el promedio.")
        elif sin:
            salida.append(f"En «{co['nombre']}» faltan columnas para: {', '.join(sin)} (van en la hoja oculta y sí cuentan).")
    if not any(u in ("ponderado", "final", "condicion") for u in usos):
        salida.append("No hay columna de promedio ponderado, nota final ni condición: solo se copiarán las notas.")
    return salida


# Hoja aparte con los pesos y la configuración (la hoja del docente queda como él la diseñó)
def _hoja_pesos(wb, reg: dict):
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation
    # se reemplaza la «Pesos» generada aquí antes; una «Pesos» propia del docente no se toca
    propia = "Pesos" in wb.sheetnames and str(wb["Pesos"]["A1"].value or "").startswith("Pesos y configuración del registro")
    nombre = "Pesos" if ("Pesos" not in wb.sheetnames or propia) else "Pesos registro"
    if nombre in wb.sheetnames:
        del wb[nombre]
    wp = wb.create_sheet(nombre)
    ref = lambda c, r: f"'{nombre}'!${c}${r}"
    f, amarillo = "Arial", PatternFill("solid", fgColor="FFFF99")
    wp["A1"] = "Pesos y configuración del registro (las celdas amarillas se pueden cambiar)"
    wp["A1"].font = Font(name=f, bold=True, size=12)
    wp.append([])
    wp.append(["Componente", "Peso"])
    for c in "AB":
        wp[f"{c}3"].font = Font(name=f, bold=True)
    pesos_comp, pesos_eval = {}, {}
    for co in reg["componentes"]:
        wp.append([co["nombre"], co["peso"] / 100])
        r = wp.max_row
        wp[f"B{r}"].number_format, wp[f"B{r}"].fill, wp[f"B{r}"].font = "0.0%", amarillo, Font(name=f, color="0000FF")
        pesos_comp[co["id"]] = ref("B", r)
    wp.append(["Total", f"=SUM(B4:B{wp.max_row})"])
    wp[f"B{wp.max_row}"].number_format = "0.0%"
    wp.append([])
    wp.append(["Evaluación", "Peso dentro del componente", "Componente"])
    for c in "ABC":
        wp[f"{c}{wp.max_row}"].font = Font(name=f, bold=True)
    for co, _, e in _evaluaciones(reg):
        wp.append([e["nombre"], e["peso"], co["nombre"]])
        r = wp.max_row
        wp[f"B{r}"].fill, wp[f"B{r}"].font = amarillo, Font(name=f, color="0000FF")
        pesos_eval[e["id"]] = ref("B", r)
    wp.append([])
    cfg = reg["config"]
    filas = {}
    for clave, et, val in (("min", "Nota mínima aprobatoria", cfg["nota_minima"]),
                           ("cero", "Notas vacías cuentan como 0 (SI/NO)", "SI" if cfg["vacias_cero"] else "NO"),
                           ("red", "Redondear la nota final (SI/NO)", "SI" if cfg["redondear"] else "NO")):
        wp.append([et, val])
        r = wp.max_row
        wp[f"B{r}"].fill, wp[f"B{r}"].font = amarillo, Font(name=f, color="0000FF")
        wp[f"B{r}"].alignment = Alignment(horizontal="center")
        filas[clave] = ref("B", r)
    dv = DataValidation(type="list", formula1='"SI,NO"')
    dv.add(f"B{wp.max_row - 1}:B{wp.max_row}")
    wp.add_data_validation(dv)
    wp.append([])
    wp.append(["Promedio de un componente = Σ(nota × peso dentro del componente) / Σ(pesos que cuentan). "
               "Promedio ponderado = Σ(promedio × peso del componente) / Σ(pesos que cuentan)."])
    for row in wp.iter_rows():
        for cel in row:
            if cel.font is None or cel.font.name != f:
                cel.font = Font(name=f, bold=cel.font.bold if cel.font else False, color=cel.font.color if cel.font else None)
    wp.column_dimensions["A"].width, wp.column_dimensions["B"].width, wp.column_dimensions["C"].width = 40, 16, 22
    return pesos_comp, pesos_eval, filas


def _copiar_estilo_fila(ws, desde: int, hasta: int):
    for c in range(1, ws.max_column + 1):
        src, dst = ws.cell(desde, c), ws.cell(hasta, c)
        if src.has_style and not dst.has_style:
            dst._style = copy(src._style)
    if ws.row_dimensions[desde].height and not ws.row_dimensions[hasta].height:
        ws.row_dimensions[hasta].height = ws.row_dimensions[desde].height


# Inserta filas antes del pie, moviendo también las celdas combinadas y las alturas de fila
def _insertar_filas(ws, fila: int, cantidad: int):
    altos = {r: ws.row_dimensions[r].height for r in range(fila, ws.max_row + 1) if ws.row_dimensions[r].height}
    combinadas = [mr for mr in ws.merged_cells.ranges if mr.min_row >= fila]
    for mr in combinadas:
        ws.merged_cells.remove(mr)
    ws.insert_rows(fila, cantidad)
    for mr in combinadas:
        mr.shift(0, cantidad)
        ws.merged_cells.add(mr)
    for r in sorted(altos, reverse=True):
        ws.row_dimensions[r + cantidad].height = altos[r]
        ws.row_dimensions[r].height = None


def llenar(ruta: Path, cfg: dict, reg: dict) -> tuple[bytes, list[str]]:
    import io

    from openpyxl import load_workbook
    wb = load_workbook(ruta)
    if cfg["hoja"] not in wb.sheetnames:
        raise ValueError(f"Tu Excel ya no tiene la hoja «{cfg['hoja']}». Vuelve a subirlo.")
    ws = wb[cfg["hoja"]]
    notas_ok = []
    usos = {c["col"]: c["uso"] for c in cfg["columnas"] if c["uso"]}
    por_uso = {}
    for col, u in usos.items():
        por_uso.setdefault(u, col)
    col_nombre = por_uso.get("nombres") or por_uso.get("apellidos") or por_uso.get("codigo")   # el listado puede ir solo con códigos
    if not col_nombre:
        raise ValueError("Indica en qué columna van los alumnos (código, o apellidos y nombres).")
    alumnos, fi = reg["alumnos"], cfg["fila_inicio"]
    cap, pie = capacidad(ws, cfg)
    if pie is not None and len(alumnos) > cap:
        _insertar_filas(ws, pie, len(alumnos) - cap)
        notas_ok.append(f"Tu plantilla tenía espacio para {cap} alumnos: se agregaron {len(alumnos) - cap} filas antes del pie "
                        f"(revisa las fórmulas propias del pie, si las tiene).")
        cap = len(alumnos)
    filas = max(len(alumnos), cap or 0)
    pesos_comp, pesos_eval, conf = _hoja_pesos(wb, reg)
    CERO, RED, MIN = conf["cero"], conf["red"], conf["min"]

    # celdas de cada evaluación y componente
    col_eval = {int(u.split(":")[1]): c for c, u in usos.items() if u.startswith("eval:")}
    col_prom = {int(u.split(":")[1]): c for c, u in usos.items() if u.startswith("prom:")}
    # con columna de resultado entran TODOS los componentes, para que la nota coincida con la de la web
    hay_resultado = any(u in por_uso for u in ("ponderado", "final", "condicion"))
    comps = [co for co in reg["componentes"] if co["evaluaciones"] and (hay_resultado or co["id"] in col_prom
                                                                       or any(e["id"] in col_eval for e in co["evaluaciones"]))]

    # lo que la plantilla no muestra se calcula en una hoja oculta, en la misma fila del alumno
    from openpyxl.utils import get_column_letter
    HC = "Cálculos registro"
    if HC in wb.sheetnames:
        del wb[HC]
    aux, wc = {}, None
    faltan = [("eval", e["id"], f"{co['nombre']} › {e['nombre']}") for co in comps for e in co["evaluaciones"]
              if e["id"] not in col_eval]               # notas sin columna (p. ej. cada trabajo, si solo está «Trabajos»)
    faltan += [("prom", co["id"], f"Prom. {co['nombre']}") for co in comps if co["id"] not in col_prom]
    if "ponderado" not in por_uso and ("final" in por_uso or "condicion" in por_uso):
        faltan.append(("pp", 0, "Promedio ponderado"))
    if "final" not in por_uso and "condicion" in por_uso:
        faltan.append(("final", 0, "Nota final"))
    if faltan:
        wc = wb.create_sheet(HC)
        wc.sheet_state = "hidden"
        wc["A1"] = "Cálculos auxiliares del registro (no editar)"
        for i, (tipo, cid, titulo) in enumerate(faltan):
            aux[(tipo, cid)] = get_column_letter(i + 2)
            wc.cell(fi - 1 if fi > 2 else 2, i + 2, titulo)
    Q = "'" + ws.title.replace("'", "''") + "'!"
    QC = "'" + HC + "'!"

    def celda(col, r, en_aux):
        return f"{Q if en_aux else ''}{col}{r}"

    def expr_prom(co, r, en_aux=False):
        evs = [(celda(col_eval[e["id"]], r, en_aux) if e["id"] in col_eval else f"{'' if en_aux else QC}{aux[('eval', e['id'])]}{r}",
                pesos_eval[e["id"]]) for e in co["evaluaciones"] if e["id"] in col_eval or ("eval", e["id"]) in aux]
        if not evs:
            return '""'
        num = "+".join(f"N({c})*{w}" for c, w in evs)
        return (f'IF(COUNT({",".join(c for c, _ in evs)})=0,IF({CERO}="SI",0,""),({num})/IF({CERO}="SI",'
                f'{"+".join(w for _, w in evs)},{"+".join(f"({c}<>{chr(34)}{chr(34)})*{w}" for c, w in evs)}))')

    def ref_prom(co, r, en_aux=False):
        if co["id"] in col_prom:
            return celda(col_prom[co["id"]], r, en_aux)
        return f"{'' if en_aux else QC}{aux[('prom', co['id'])]}{r}"

    def expr_pp(r, en_aux=False):
        if not comps:
            return '""'
        P = [(ref_prom(co, r, en_aux), pesos_comp[co["id"]]) for co in comps]
        num = "+".join(f"N({p})*{w}" for p, w in P)
        den_eval = "+".join(f'({p}<>"")*{w}' for p, w in P)
        return f'IF(COUNT({",".join(p for p, _ in P)})=0,"",IFERROR(({num})/IF({CERO}="SI",{"+".join(w for _, w in P)},{den_eval}),""))'

    def ref_pp(r, en_aux=False):
        if "ponderado" in por_uso:
            return celda(por_uso["ponderado"], r, en_aux)
        return f"{'' if en_aux else QC}{aux[('pp', 0)]}{r}"

    def expr_final(r, en_aux=False):
        pp = ref_pp(r, en_aux)
        return f'IF({pp}="","",IF({RED}="SI",ROUND({pp},0),ROUND({pp},2)))'

    def ref_final(r):
        return f"{por_uso['final']}{r}" if "final" in por_uso else f"{QC}{aux[('final', 0)]}{r}"

    def valor(e, a):
        if e.get("tarea_id"):
            x = reg["notas_tarea"].get(f"{e['tarea_id']}_{a['id']}")
            if x and x["confirmada"]:
                return x["nota"]
        return reg["notas"].get(f"{e['id']}_{a['id']}")

    evals = {e["id"]: e for _, _, e in _evaluaciones(reg)}
    for k in range(filas):
        r = fi + k
        _copiar_estilo_fila(ws, max(r - 2, fi), r)  # r-2: respeta filas intercaladas (cebra)
        a = alumnos[k] if k < len(alumnos) else None
        con_nombre = lambda f: f'=IF({col_nombre}{r}="","",{f})'
        for col, u in usos.items():
            cel = ws[f"{col}{r}"]
            if u == "numero":
                cel.value = k + 1 if a else None
            elif u == "codigo":
                cel.value = (a["codigo"] or None) if a else None
            elif u == "nombres":
                cel.value = a["nombres"] if a else None
            elif u in ("apellidos", "solo_nombres"):
                cel.value = _partir_nombre(a["nombres"])[0 if u == "apellidos" else 1] if a else None
            elif u.startswith("eval:"):
                e = evals.get(int(u.split(":")[1]))
                cel.value = valor(e, a) if (a and e) else None
            elif u.startswith("prom:"):
                co = next((x for x in reg["componentes"] if x["id"] == int(u.split(":")[1])), None)
                cel.value = con_nombre(expr_prom(co, r)) if co else None
                if cel.number_format == "General":
                    cel.number_format = "0.00"
            elif u == "ponderado":
                cel.value = con_nombre(expr_pp(r))
                if cel.number_format == "General":
                    cel.number_format = "0.00"
            elif u == "final":
                cel.value = con_nombre(expr_final(r))
            elif u == "condicion":
                cel.value = con_nombre(f'IF({ref_final(r)}="","",IF({ref_final(r)}>={MIN},"Aprobado","Desaprobado"))')
        if wc is not None:
            nom = f"{Q}{col_nombre}{r}"
            for (tipo, cid), col in aux.items():
                if tipo == "eval":
                    wc[f"{col}{r}"] = valor(evals[cid], a) if (a and cid in evals) else None
                    continue
                if tipo == "prom":
                    co = next(x for x in reg["componentes"] if x["id"] == cid)
                    f = expr_prom(co, r, True)
                else:
                    f = expr_pp(r, True) if tipo == "pp" else expr_final(r, True)
                wc[f"{col}{r}"] = f'=IF({nom}="","",{f})'
    # fórmulas propias de la plantilla (columnas sin uso): se copian ajustadas a cada alumno
    from openpyxl.formula.translate import Translator
    for cc in cfg["columnas"]:
        if cc.get("uso"):
            continue
        base = ws[f"{cc['col']}{fi}"].value
        if not (isinstance(base, str) and base.startswith("=")):
            continue
        for k in range(1, filas):
            dst = ws[f"{cc['col']}{fi + k}"]
            if dst.value is None or (isinstance(dst.value, str) and dst.value.startswith("=")):
                dst.value = Translator(base, origin=f"{cc['col']}{fi}").translate_formula(f"{cc['col']}{fi + k}")
    # validación 0–20 en las columnas de notas (no cambia el aspecto)
    from openpyxl.worksheet.datavalidation import DataValidation
    if col_eval:
        dv = DataValidation(type="decimal", operator="between", formula1="0", formula2="20", allow_blank=True,
                            error="La nota debe estar entre 0 y 20.", showErrorMessage=True)
        for c in col_eval.values():
            dv.add(f"{c}{fi}:{c}{fi + filas - 1}")
        ws.add_data_validation(dv)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue(), notas_ok
