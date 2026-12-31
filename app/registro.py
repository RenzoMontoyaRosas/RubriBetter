# Registro de notas del curso: promedio ponderado, Excel con fórmulas y plantilla del docente
import io
import re
import sqlite3
from datetime import datetime
from urllib.parse import quote

from pathlib import Path

from fastapi import APIRouter, Body, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from . import formato_doc, ia, notas_demo, plantilla
from .bd import Jsonb

PLANTILLAS = Path(__file__).resolve().parents[1] / "uploads" / "plantillas"

FILAS_EXTRA = 10            # filas vacías con fórmulas al final del Excel, para agregar alumnos allí mismo


def _clave(nombre: str) -> str:
    return re.sub(r"\s+", " ", ia._norm(nombre)).strip()


# Asocia cada trabajo subido a un alumno del curso (por código o por nombre); si no existe, lo crea
def sincronizar_alumnos(c, curso_id: int) -> None:
    alumnos = c.execute("SELECT id, codigo, nombres FROM alumno WHERE curso_id = %s", (curso_id,)).fetchall()
    por_codigo = {a["codigo"].strip().lower(): a for a in alumnos if a["codigo"]}
    por_nombre = {_clave(a["nombres"]): a for a in alumnos}
    pendientes = c.execute("""SELECT e.id, e.estudiante, e.codigo FROM entrega e JOIN tarea t ON t.id = e.tarea_id
                               WHERE t.curso_id = %s AND e.alumno_id IS NULL ORDER BY e.id""", (curso_id,)).fetchall()
    for e in pendientes:
        cod = (e["codigo"] or "").strip()
        a = por_codigo.get(cod.lower()) if cod else None
        a = a or por_nombre.get(_clave(e["estudiante"]))
        if not a:
            a = c.execute("INSERT INTO alumno (curso_id, codigo, nombres) VALUES (%s,%s,%s) RETURNING id, codigo, nombres",
                          (curso_id, cod or None, e["estudiante"].strip())).fetchone()
        elif cod and not a["codigo"] and cod.lower() not in por_codigo:
            c.execute("UPDATE alumno SET codigo = %s WHERE id = %s", (cod, a["id"]))
            a = {**a, "codigo": cod}
        if a["codigo"]:
            por_codigo[a["codigo"].strip().lower()] = a
        por_nombre[_clave(a["nombres"])] = a
        c.execute("UPDATE entrega SET alumno_id = %s WHERE id = %s", (a["id"], e["id"]))


def cargar(c, curso: dict) -> dict:
    cid = curso["id"]
    sincronizar_alumnos(c, cid)
    comps = c.execute("SELECT id, nombre, peso FROM componente WHERE curso_id = %s ORDER BY orden, id", (cid,)).fetchall()
    evals = c.execute("""SELECT ev.id, ev.componente_id, ev.nombre, ev.peso, ev.tarea_id, t.titulo AS tarea
                           FROM evaluacion ev JOIN componente co ON co.id = ev.componente_id
                           LEFT JOIN tarea t ON t.id = ev.tarea_id
                          WHERE co.curso_id = %s ORDER BY ev.orden, ev.id""", (cid,)).fetchall()
    alumnos = c.execute("""SELECT a.id, a.codigo, a.nombres, a.demo, (SELECT COUNT(*) FROM entrega e WHERE e.alumno_id = a.id) AS trabajos
                             FROM alumno a WHERE a.curso_id = %s ORDER BY a.nombres, a.id""", (cid,)).fetchall()
    if any(a["demo"] for a in alumnos):   # con datos de muestra, el listado y el Excel muestran solo esos alumnos
        alumnos = [a for a in alumnos if a["demo"]]
    notas = {f"{n['evaluacion_id']}_{n['alumno_id']}": float(n["valor"]) for n in c.execute(
        """SELECT n.evaluacion_id, n.alumno_id, n.valor FROM nota n JOIN evaluacion ev ON ev.id = n.evaluacion_id
             JOIN componente co ON co.id = ev.componente_id WHERE co.curso_id = %s""", (cid,)).fetchall()}
    # Notas de tareas por "tarea_alumno" (la nota a mano solo cuenta si no hay calificación confirmada)
    de_tareas = {}
    for n in c.execute("""SELECT e.tarea_id AS tid, e.alumno_id AS aid, ca.nota, ca.estado
                            FROM entrega e JOIN tarea t ON t.id = e.tarea_id JOIN calificacion ca ON ca.entrega_id = e.id
                           WHERE t.curso_id = %s AND e.alumno_id IS NOT NULL AND ca.nota IS NOT NULL""", (cid,)).fetchall():
        k, conf = f"{n['tid']}_{n['aid']}", n["estado"] == "CONFIRMADA"
        previo = de_tareas.get(k)
        if not previo or (conf, float(n["nota"])) > (previo["confirmada"], previo["nota"]):   # si hay varias: la confirmada y mayor
            de_tareas[k] = {"nota": float(n["nota"]), "confirmada": conf}
    tareas = c.execute("SELECT id, titulo FROM tarea WHERE curso_id = %s ORDER BY id", (cid,)).fetchall()
    d = {
        "curso": {k: curso.get(k) for k in ("id", "nombre", "codigo", "periodo")},
        "config": {"nota_minima": float(curso["nota_minima"]), "vacias_cero": curso["vacias_cero"], "redondear": curso["redondear"]},
        "componentes": [{"id": co["id"], "nombre": co["nombre"], "peso": float(co["peso"]),
                         "evaluaciones": [{"id": e["id"], "nombre": e["nombre"], "peso": float(e["peso"]), "tarea_id": e["tarea_id"],
                                           "tarea": e["tarea"]} for e in evals if e["componente_id"] == co["id"]]} for co in comps],
        "alumnos": alumnos, "notas": notas, "notas_tarea": de_tareas, "tareas": tareas,
    }
    d["plantilla"] = None
    if curso.get("plantilla") and curso.get("plantilla_ruta") and (PLANTILLAS.parent.parent / curso["plantilla_ruta"]).exists():
        cfg = curso["plantilla"]
        d["plantilla"] = {**cfg, "nombre": curso["plantilla_nombre"], "avisos": plantilla.avisos(d, cfg)}
    return d


def _num(x, lo, hi, nombre):
    try:
        v = float(x)
    except (TypeError, ValueError):
        raise HTTPException(422, f"{nombre}: no es un número.")
    if not lo <= v <= hi:
        raise HTTPException(422, f"{nombre}: debe estar entre {lo:g} y {hi:g}.")
    return v


# Guarda todo el registro; los id negativos son filas nuevas creadas en la web
def guardar(c, curso_id: int, b: dict) -> None:
    cfg = b.get("config") or {}
    c.execute("UPDATE curso SET nota_minima = %s, vacias_cero = %s, redondear = %s WHERE id = %s",
              (_num(cfg.get("nota_minima", 10.5), 0, 20, "Nota mínima"), bool(cfg.get("vacias_cero")), bool(cfg.get("redondear", True)), curso_id))
    comps = b.get("componentes") or []
    if comps and abs(sum(_num(co.get("peso"), 0, 100, f"Peso de «{co.get('nombre')}»") for co in comps) - 100) > 0.01:
        raise HTTPException(422, "Los pesos de los componentes deben sumar 100 %.")
    tareas_curso = {r["id"] for r in c.execute("SELECT id FROM tarea WHERE curso_id = %s", (curso_id,)).fetchall()}
    usadas = set()
    ids_eval, ids_comp = {}, set()
    for i, co in enumerate(comps, 1):
        nombre = str(co.get("nombre") or "").strip()[:80]
        if not nombre:
            raise HTTPException(422, "Cada componente necesita un nombre.")
        existe = co.get("id") and int(co["id"]) > 0 and c.execute(
            "SELECT 1 FROM componente WHERE id = %s AND curso_id = %s", (co["id"], curso_id)).fetchone()
        if existe:
            cid_ = int(co["id"])
            c.execute("UPDATE componente SET orden=%s, nombre=%s, peso=%s WHERE id=%s", (i, nombre, float(co["peso"]), cid_))
        else:
            cid_ = c.execute("INSERT INTO componente (curso_id, orden, nombre, peso) VALUES (%s,%s,%s,%s) RETURNING id",
                             (curso_id, i, nombre, float(co["peso"]))).fetchone()["id"]
        ids_comp.add(cid_)
        for j, ev in enumerate(co.get("evaluaciones") or [], 1):
            en = str(ev.get("nombre") or "").strip()[:80]
            if not en:
                raise HTTPException(422, f"Hay una evaluación sin nombre en «{nombre}».")
            peso = _num(ev.get("peso", 1), 0.01, 100, f"Peso relativo de «{en}»")
            tid = int(ev["tarea_id"]) if ev.get("tarea_id") else None
            if tid and (tid not in tareas_curso or tid in usadas):
                raise HTTPException(422, f"La tarea de «{en}» no es del curso o ya está usada en otra evaluación.")
            if tid:
                usadas.add(tid)
            existe = ev.get("id") and int(ev["id"]) > 0 and c.execute(
                """SELECT 1 FROM evaluacion ev JOIN componente co ON co.id = ev.componente_id
                    WHERE ev.id = %s AND co.curso_id = %s""", (ev["id"], curso_id)).fetchone()
            if existe:
                eid = int(ev["id"])
                c.execute("UPDATE evaluacion SET tarea_id = NULL WHERE id = %s", (eid,))      # evita choques de UNIQUE al reordenar
                c.execute("UPDATE evaluacion SET componente_id=%s, orden=%s, nombre=%s, peso=%s WHERE id=%s", (cid_, j, en, peso, eid))
            else:
                eid = c.execute("INSERT INTO evaluacion (componente_id, orden, nombre, peso) VALUES (%s,%s,%s,%s) RETURNING id",
                                (cid_, j, en, peso)).fetchone()["id"]
            ids_eval[str(ev.get("id"))] = (eid, tid)
    c.execute("DELETE FROM componente WHERE curso_id = %s AND NOT (id = ANY(%s))", (curso_id, list(ids_comp) or [0]))
    c.execute("""DELETE FROM evaluacion ev USING componente co WHERE co.id = ev.componente_id AND co.curso_id = %s
                 AND NOT (ev.id = ANY(%s))""", (curso_id, [e for e, _ in ids_eval.values()] or [0]))
    for eid, tid in ids_eval.values():
        if tid:
            c.execute("UPDATE evaluacion SET tarea_id = %s WHERE id = %s", (tid, eid))

    # Alumnos
    ids_alu, vistos = {}, set()
    for a in b.get("alumnos") or []:
        nombres = re.sub(r"\s+", " ", str(a.get("nombres") or "")).strip()[:150]
        codigo = str(a.get("codigo") or "").strip()[:30] or None
        if not nombres:
            continue
        if codigo and codigo.lower() in vistos:
            raise HTTPException(422, f"El código {codigo} está repetido en la lista de alumnos.")
        if codigo:
            vistos.add(codigo.lower())
        existe = a.get("id") and int(a["id"]) > 0 and c.execute(
            "SELECT 1 FROM alumno WHERE id = %s AND curso_id = %s", (a["id"], curso_id)).fetchone()
        if existe:
            aid = int(a["id"])
            c.execute("UPDATE alumno SET codigo = NULL WHERE id = %s", (aid,))                # evita choques al intercambiar códigos
        else:
            aid = c.execute("INSERT INTO alumno (curso_id, codigo, nombres) VALUES (%s,NULL,%s) RETURNING id",
                            (curso_id, nombres)).fetchone()["id"]
        ids_alu[str(a.get("id"))] = (aid, codigo, nombres)
    # Borra los quitados en la web (salvo los que tienen trabajos) antes de poner códigos: así se puede reusar su código
    c.execute("""DELETE FROM alumno a WHERE a.curso_id = %s AND NOT (a.id = ANY(%s))
                 AND NOT EXISTS (SELECT 1 FROM entrega e WHERE e.alumno_id = a.id)""",
              (curso_id, [x[0] for x in ids_alu.values()] or [0]))
    for aid, codigo, nombres in ids_alu.values():
        try:
            c.execute("UPDATE alumno SET codigo = %s, nombres = %s WHERE id = %s", (codigo, nombres, aid))
        except sqlite3.IntegrityError:
            raise HTTPException(422, f"El código {codigo} ya lo tiene otro alumno del curso (uno con trabajos subidos). "
                                     "Usa otro código o corrige el de ese alumno.")

    # Notas escritas a mano (en evaluaciones de tarea solo valen si no hay calificación confirmada)
    demo_prev = {(n["evaluacion_id"], n["alumno_id"]): float(n["valor"]) for n in c.execute(
        """SELECT n.evaluacion_id, n.alumno_id, n.valor FROM nota n JOIN alumno a ON a.id = n.alumno_id
            WHERE a.curso_id = %s AND n.demo""", (curso_id,)).fetchall()}
    c.execute("""DELETE FROM nota n USING evaluacion ev, componente co WHERE ev.id = n.evaluacion_id
                 AND co.id = ev.componente_id AND co.curso_id = %s""", (curso_id,))
    filas = []
    for k, v in (b.get("notas") or {}).items():
        if v is None or v == "":
            continue
        e_tmp, a_tmp = k.split("_", 1)
        ev, alu = ids_eval.get(e_tmp), ids_alu.get(a_tmp)
        if not ev or not alu:
            continue
        filas.append((ev[0], alu[0], _num(v, 0, 20, "Nota")))
    if filas:
        with c.cursor() as cur:
            cur.executemany("INSERT INTO nota (evaluacion_id, alumno_id, valor, demo) VALUES (%s,%s,%s,%s)",
                            [(e, a, v, demo_prev.get((e, a)) == v) for e, a, v in filas])   # lo inventado sigue marcado


# ---- Excel con fórmulas
def excel(d: dict, docente: str = "") -> bytes:
    from openpyxl import Workbook
    from openpyxl.comments import Comment
    from openpyxl.formatting.rule import CellIsRule, FormulaRule
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter as L
    from openpyxl.worksheet.datavalidation import DataValidation

    F = "Arial"
    fnt = lambda **k: Font(name=F, size=k.pop("size", 10), **k)
    relleno = lambda c: PatternFill("solid", fgColor=c)
    fino = Side(style="thin", color="A6A6A6")
    caja = Border(left=fino, right=fino, top=fino, bottom=fino)
    centro = Alignment(horizontal="center", vertical="center", wrap_text=True)
    AZUL, VERDE, AMARILLO = "0000FF", "006100", "FFFF99"
    cfg, comps, alumnos = d["config"], d["componentes"], d["alumnos"]
    curso = d["curso"]

    wb = Workbook()
    ws = wb.active
    ws.title = "Registro"
    wp = wb.create_sheet("Pesos")

    # ---- Hoja Pesos: pesos de componentes y configuración (celdas amarillas editables)
    wp["A1"] = "Pesos y configuración del registro"
    wp["A1"].font = fnt(bold=True, size=14)
    wp["A2"] = "Las celdas amarillas se pueden cambiar: la hoja «Registro» se recalcula sola."
    wp["A2"].font = fnt(italic=True, color="595959")
    for col, t in zip("ABC", ("Componente", "Peso", "Evaluaciones")):
        wp[f"{col}4"] = t
        wp[f"{col}4"].font = fnt(bold=True, color="FFFFFF")
        wp[f"{col}4"].fill = relleno("1F3864")
        wp[f"{col}4"].alignment = centro
    ref_peso = []
    for i, co in enumerate(comps):
        r = 5 + i
        wp[f"A{r}"] = co["nombre"]
        wp[f"B{r}"] = round(co["peso"] / 100, 6)
        wp[f"B{r}"].number_format = "0.0%"
        wp[f"B{r}"].font, wp[f"B{r}"].fill = fnt(color=AZUL), relleno(AMARILLO)
        wp[f"C{r}"] = ", ".join(e["nombre"] for e in co["evaluaciones"]) or "(sin evaluaciones)"
        ref_peso.append(f"Pesos!$B${r}")
    rt = 5 + len(comps)
    wp[f"A{rt}"] = "Total"
    wp[f"A{rt}"].font = fnt(bold=True)
    wp[f"B{rt}"] = f"=SUM(B5:B{rt - 1})" if comps else 0
    wp[f"B{rt}"].number_format = "0.0%"
    wp[f"B{rt}"].font = fnt(bold=True)
    wp[f"C{rt}"] = f'=IF(ROUND(B{rt},4)=1,"OK: suman 100 %","Revisa: los pesos deben sumar 100 %")'
    for r in range(4, rt + 1):
        for col in "ABC":
            wp[f"{col}{r}"].border = caja
            if r > 4 and col != "B":
                wp[f"{col}{r}"].font = fnt(bold=r == rt)
    rc = rt + 2
    opciones = [("Nota mínima aprobatoria", cfg["nota_minima"], "0.0#", "Desde esta nota (incluida) la condición es «Aprobado»."),
                ("Notas vacías cuentan como 0", "SI" if cfg["vacias_cero"] else "NO", None,
                 "NO = promedio solo con lo ya evaluado (avance). SI = lo vacío vale 0 (cierre del semestre)."),
                ("Redondear la nota final", "SI" if cfg["redondear"] else "NO", None, "SI = nota final entera (10,5 → 11).")]
    for k, (et, val, fmt, ayuda) in enumerate(opciones):
        r = rc + k
        wp[f"A{r}"], wp[f"B{r}"], wp[f"C{r}"] = et, val, ayuda
        wp[f"A{r}"].font, wp[f"C{r}"].font = fnt(bold=True), fnt(italic=True, color="595959")
        wp[f"B{r}"].font, wp[f"B{r}"].fill, wp[f"B{r}"].border = fnt(color=AZUL), relleno(AMARILLO), caja
        wp[f"B{r}"].alignment = Alignment(horizontal="center")
        if fmt:
            wp[f"B{r}"].number_format = fmt
    MINIMA, CERO, REDONDEO = f"Pesos!$B${rc}", f"Pesos!$B${rc + 1}", f"Pesos!$B${rc + 2}"
    dv_si = DataValidation(type="list", formula1='"SI,NO"', allow_blank=False)
    dv_si.add(f"B{rc + 1}:B{rc + 2}")
    dv_min = DataValidation(type="decimal", operator="between", formula1="0", formula2="20")
    dv_min.add(f"B{rc}")
    dv_peso = DataValidation(type="decimal", operator="between", formula1="0", formula2="1",
                             error="Escribe el peso como porcentaje (por ejemplo 20 %).", showErrorMessage=True)
    if comps:
        dv_peso.add(f"B5:B{rt - 1}")
    for dv in (dv_si, dv_min, dv_peso):
        wp.add_data_validation(dv)
    rl = rc + 4
    leyenda = ["Cómo se calcula",
               "Promedio de un componente = Σ(nota × peso relativo) / Σ(peso relativo). El peso relativo está en la fila 6 del Registro.",
               "Promedio ponderado = Σ(promedio del componente × peso del componente) / Σ(pesos que cuentan).",
               "Nota final = promedio ponderado (redondeado si así se indica). Condición = Aprobado si la nota final ≥ nota mínima.",
               "Colores en el Registro: azul = nota escrita a mano · verde = nota tomada de una tarea calificada en Rúbricas con IA · "
               "amarillo = celda editable de configuración.",
               "Para agregar alumnos en Excel, usa las filas vacías al final de la lista: las fórmulas ya están puestas."]
    for k, t in enumerate(leyenda):
        wp[f"A{rl + k}"] = t
        wp[f"A{rl + k}"].font = fnt(bold=k == 0, color="000000" if k == 0 else "404040")
    wp.column_dimensions["A"].width, wp.column_dimensions["B"].width, wp.column_dimensions["C"].width = 32, 12, 70

    # ---- Hoja Registro
    H1, H2, HW, R0 = 4, 5, 6, 7
    n_filas = len(alumnos) + FILAS_EXTRA
    RF = R0 + n_filas - 1
    titulo = f"Registro de notas — {curso['nombre']}"
    ws["A1"] = titulo
    ws["A1"].font = fnt(bold=True, size=14)
    ws["A2"] = " · ".join(x for x in [f"Código: {curso['codigo']}" if curso.get("codigo") else "", f"Periodo: {curso['periodo']}" if curso.get("periodo") else "",
                                     f"Docente: {docente}" if docente else "", f"Generado: {datetime.now():%d/%m/%Y %H:%M}"] if x)
    ws["A2"].font = fnt(color="595959")
    ws["A3"] = "Nota mínima aprobatoria:"
    ws["A3"].font = fnt(bold=True)
    ws["D3"] = f"={MINIMA}"
    ws["D3"].font = fnt(bold=True, color="008000")
    ws["E3"] = "(se cambia en la hoja «Pesos»)"
    ws["E3"].font = fnt(italic=True, color="808080")

    def cab(celda, texto, fondo="1F3864", color="FFFFFF", negrita=True):
        ws[celda] = texto
        ws[celda].font = fnt(bold=negrita, color=color)
        ws[celda].fill = relleno(fondo)
        ws[celda].alignment = centro
        ws[celda].border = caja

    for col, t, w in (("A", "N°", 5), ("B", "Código", 13), ("C", "Apellidos y nombres", 36)):
        ws.merge_cells(f"{col}{H1}:{col}{H2}")
        cab(f"{col}{H1}", t)
        ws[f"{col}{H2}"].border = caja
        ws.column_dimensions[col].width = w
    ws[f"C{HW}"] = "Peso relativo dentro del componente →"
    ws[f"C{HW}"].font = fnt(italic=True, color="595959")
    ws[f"C{HW}"].alignment = Alignment(horizontal="right")

    col = 4
    proms, notas_cols = [], []
    for i, co in enumerate(comps):
        evs = co["evaluaciones"]
        ini = col
        for e in evs:
            Lc = L(col)
            cab(f"{Lc}{H2}", e["nombre"], "D9E1F2", "000000")
            if e.get("tarea_id"):
                ws[f"{Lc}{H2}"].comment = Comment(f"Nota tomada de la tarea «{e.get('tarea') or ''}» (calificación confirmada).", "Rúbricas con IA")
            ws[f"{Lc}{HW}"] = e["peso"]
            ws[f"{Lc}{HW}"].font, ws[f"{Lc}{HW}"].fill = fnt(color=AZUL, size=9), relleno(AMARILLO)
            ws[f"{Lc}{HW}"].alignment, ws[f"{Lc}{HW}"].border = Alignment(horizontal="center"), caja
            ws.column_dimensions[Lc].width = min(max(11, len(e['nombre']) * 0.75), 20)   # nombres largos sin cortar
            notas_cols.append((col, e))
            col += 1
        Lp = L(col)
        cab(f"{Lp}{H2}", "Promedio", "BDD7EE", "000000")
        ws.column_dimensions[Lp].width = 11
        nombre = co["nombre"].replace('"', '""')
        ws.merge_cells(start_row=H1, start_column=ini, end_row=H1, end_column=col)
        cab(f"{L(ini)}{H1}", f'="{nombre} ("&ROUND({ref_peso[i]}*100,2)&" %)"')
        for k in range(ini, col + 1):
            ws.cell(H1, k).border = caja
        proms.append((col, ini, col - 1 if evs else None))
        col += 1
    C_PP, C_NF, C_CO = col, col + 1, col + 2
    for k, (t, w) in zip((C_PP, C_NF, C_CO), (("Promedio ponderado", 13), ("Nota final", 11), ("Condición", 14))):
        ws.merge_cells(start_row=H1, start_column=k, end_row=H2, end_column=k)
        cab(f"{L(k)}{H1}", t, "375623")
        ws.cell(H2, k).border = caja
        ws.column_dimensions[L(k)].width = w
    ws.row_dimensions[H1].height, ws.row_dimensions[H2].height = 22, 34

    def valor(e, a):
        if e.get("tarea_id"):
            x = d["notas_tarea"].get(f"{e['tarea_id']}_{a['id']}")
            if x and x["confirmada"]:
                return x["nota"], True
        v = d["notas"].get(f"{e['id']}_{a['id']}")
        return (v, False) if v is not None else None
    for n in range(n_filas):
        r = R0 + n
        a = alumnos[n] if n < len(alumnos) else None
        ws[f"A{r}"] = f'=IF(C{r}="","",ROW()-{R0 - 1})'
        if a:
            ws[f"B{r}"], ws[f"C{r}"] = a["codigo"] or "", a["nombres"]
        for k, e in notas_cols:
            celda = ws.cell(r, k)
            if a:
                v = valor(e, a)
                if v:
                    celda.value = v[0]
                    celda.font = fnt(color=VERDE if v[1] else AZUL)
            if celda.font.color is None or celda.value is None:
                celda.font = fnt(color=VERDE if e.get("tarea_id") else AZUL)
            celda.number_format = "0.0#"
            celda.alignment = Alignment(horizontal="center")
        for cp, ci, cf in proms:
            if cf is None:
                f = '=""'
            else:
                rng, w = f"{L(ci)}{r}:{L(cf)}{r}", f"{L(ci)}${HW}:{L(cf)}${HW}"
                f = (f'=IF(C{r}="","",IF(COUNT({rng})=0,IF({CERO}="SI",0,""),IF({CERO}="SI",'
                     f'SUMPRODUCT({rng},{w})/SUM({w}),SUMPRODUCT({rng},{w})/SUMPRODUCT(--({rng}<>""),{w}))))')
            ws.cell(r, cp, f).number_format = "0.00"
            ws.cell(r, cp).font = fnt(bold=True)
            ws.cell(r, cp).fill = relleno("F2F2F2")
            ws.cell(r, cp).alignment = Alignment(horizontal="center")
        if proms:
            P = [f"{L(cp)}{r}" for cp, _, _ in proms]
            num = "+".join(f"N({p})*{w}" for p, w in zip(P, ref_peso))
            den_todos = "+".join(ref_peso)
            den_eval = "+".join(f'({p}<>"")*{w}' for p, w in zip(P, ref_peso))
            fpp = (f'=IF(C{r}="","",IF(COUNT({",".join(P)})=0,"",IFERROR(({num})/IF({CERO}="SI",{den_todos},{den_eval}),"")))')
        else:
            fpp = '=""'
        pp, nf = f"{L(C_PP)}{r}", f"{L(C_NF)}{r}"
        ws.cell(r, C_PP, fpp).number_format = "0.00"
        ws.cell(r, C_NF, f'=IF({pp}="","",IF({REDONDEO}="SI",ROUND({pp},0),ROUND({pp},2)))').number_format = "0.##"
        ws.cell(r, C_CO, f'=IF({nf}="","",IF({nf}>={MINIMA},"Aprobado","Desaprobado"))')
        for k, negrita in ((C_PP, True), (C_NF, True), (C_CO, False)):
            ws.cell(r, k).font = fnt(bold=negrita)
            ws.cell(r, k).fill = relleno("E2EFDA")
            ws.cell(r, k).alignment = Alignment(horizontal="center")
        for k in range(1, C_CO + 1):
            ws.cell(r, k).border = caja
        ws.cell(r, 3).alignment = Alignment(horizontal="left")

    # Resumen del aula
    rs = RF + 2
    columnas_num = [k for k, _ in notas_cols] + [cp for cp, _, _ in proms] + [C_PP, C_NF]
    for j, (et, fun) in enumerate((("Promedio del aula", "AVERAGE"), ("Nota más alta", "MAX"), ("Nota más baja", "MIN"))):
        r = rs + j
        ws[f"C{r}"] = et
        ws[f"C{r}"].font = fnt(bold=True)
        ws[f"C{r}"].alignment = Alignment(horizontal="right")
        for k in columnas_num:
            rng = f"{L(k)}{R0}:{L(k)}{RF}"
            ws.cell(r, k, f'=IF(COUNT({rng})=0,"",ROUND({fun}({rng}),2))').number_format = "0.00"
            ws.cell(r, k).font = fnt(bold=True, color="404040")
            ws.cell(r, k).alignment = Alignment(horizontal="center")
            ws.cell(r, k).border = caja
    rng_co = f"{L(C_CO)}{R0}:{L(C_CO)}{RF}"
    for j, (et, val) in enumerate((("Aprobados", "Aprobado"), ("Desaprobados", "Desaprobado"))):
        r = rs + 4 + j                                   # debajo del resumen, para no pisar la columna «Nota final»
        ws.cell(r, C_CO, f'=COUNTIF({rng_co},"{val}")')
        ws.cell(r, C_NF, et).font = fnt(bold=True)
        ws.cell(r, C_NF).alignment = Alignment(horizontal="right")
        ws.cell(r, C_CO).font = fnt(bold=True)
        ws.cell(r, C_CO).alignment = Alignment(horizontal="center")
        ws.cell(r, C_CO).border = caja

    # Validación de notas (0 a 20)
    if notas_cols:
        dv = DataValidation(type="decimal", operator="between", formula1="0", formula2="20", allow_blank=True,
                            error="La nota debe estar entre 0 y 20.", errorTitle="Nota no válida", showErrorMessage=True)
        for k, _ in notas_cols:
            dv.add(f"{L(k)}{R0}:{L(k)}{RF}")
        ws.add_data_validation(dv)
    ws.freeze_panes = f"D{R0}"
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = f"{H1}:{H2}"
    # Todo en blanco y negro: sin fondos, letra negra y bordes negros
    from copy import copy
    negro = Side(style="thin", color="000000")
    for hoja in wb.worksheets:
        hoja.sheet_properties.tabColor = None
        for fila in hoja.iter_rows():
            for celda in fila:
                celda.fill = PatternFill(fill_type=None)
                if celda.font and celda.font.color is not None:
                    f = copy(celda.font)
                    f.color = "000000"
                    celda.font = f
                bd = celda.border
                if any(x is not None and x.style for x in (bd.left, bd.right, bd.top, bd.bottom)):
                    celda.border = Border(left=negro, right=negro, top=negro, bottom=negro)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---- API
def crear_router(get_db, docente_actual) -> APIRouter:
    r = APIRouter(prefix="/api/cursos", tags=["registro de notas"])

    def curso_propio(c, curso_id: int, did: int) -> dict:
        cu = c.execute("SELECT * FROM curso WHERE id = %s AND docente_id = %s", (curso_id, did)).fetchone()
        if not cu:
            raise HTTPException(404, "Curso no encontrado.")
        return cu

    @r.get("/{curso_id}/registro")
    def ver(curso_id: int, did: int = Depends(docente_actual), c=Depends(get_db)):
        return cargar(c, curso_propio(c, curso_id, did))

    @r.put("/{curso_id}/registro")
    def editar(curso_id: int, b: dict = Body(...), did: int = Depends(docente_actual), c=Depends(get_db)):
        curso_propio(c, curso_id, did)
        with c.transaccion():                # todo el registro se guarda junto (o nada, si hay un error)
            guardar(c, curso_id, b)
        return cargar(c, curso_propio(c, curso_id, did))

    # ---- Plantilla de Excel del docente
    def _ruta(cu) -> Path:
        return PLANTILLAS.parent.parent / cu["plantilla_ruta"]

    # Sube el formato del docente (Excel, o PDF/Word convertido a Excel) y detecta sus columnas
    @r.post("/{curso_id}/registro/plantilla")
    async def subir_plantilla(curso_id: int, archivo: UploadFile = File(...), did: int = Depends(docente_actual), c=Depends(get_db)):
        cu = curso_propio(c, curso_id, did)
        nombre = archivo.filename or "formato"
        if not nombre.lower().endswith((".xlsx", ".xlsm", ".pdf", ".docx")):
            raise HTTPException(400, "Sube tu formato en Excel (.xlsx), PDF o Word (.docx). Si es .xls o .doc, guárdalo como .xlsx o .docx.")
        PLANTILLAS.mkdir(parents=True, exist_ok=True)
        destino = PLANTILLAS / f"curso_{curso_id}.xlsx"
        datos, conversion = await archivo.read(), None
        if nombre.lower().endswith((".pdf", ".docx")):
            try:
                datos, conversion = formato_doc.convertir(nombre, datos)
            except Exception as e:
                raise HTTPException(400, f"No se pudo leer la tabla del documento: {e}")
        destino.write_bytes(datos)
        try:
            cfg = plantilla.detectar(destino, cargar(c, cu))
        except Exception as e:
            destino.unlink(missing_ok=True)
            raise HTTPException(400, f"No se pudo leer el Excel: {e}")
        if conversion:
            cfg["origen"] = {"archivo": nombre[:255], **conversion}
        c.execute("UPDATE curso SET plantilla_nombre = %s, plantilla_ruta = %s, plantilla = %s WHERE id = %s",
                  (nombre[:255], str(destino.relative_to(PLANTILLAS.parent.parent)), Jsonb(cfg), curso_id))
        return cargar(c, curso_propio(c, curso_id, did))

    # Vuelve a detectar con otra hoja o fila de encabezados (reinicia las sugerencias)
    @r.post("/{curso_id}/registro/plantilla/detectar")
    def redetectar(curso_id: int, b: dict = Body(...), did: int = Depends(docente_actual), c=Depends(get_db)):
        cu = curso_propio(c, curso_id, did)
        if not cu["plantilla"]:
            raise HTTPException(404, "Primero sube tu Excel.")
        fila = int(b["fila_encabezado"]) if b.get("fila_encabezado") else None
        cfg = plantilla.detectar(_ruta(cu), cargar(c, cu), b.get("hoja"), fila)
        if cu["plantilla"].get("origen"):
            cfg["origen"] = cu["plantilla"]["origen"]
        c.execute("UPDATE curso SET plantilla = %s WHERE id = %s", (Jsonb(cfg), curso_id))
        return cargar(c, curso_propio(c, curso_id, did))

    # Guarda qué es cada columna y desde qué fila van los alumnos
    @r.put("/{curso_id}/registro/plantilla")
    def asignar(curso_id: int, b: dict = Body(...), did: int = Depends(docente_actual), c=Depends(get_db)):
        cu = curso_propio(c, curso_id, did)
        cfg = dict(cu["plantilla"] or {})
        if not cfg:
            raise HTTPException(404, "Primero sube tu Excel.")
        reg = cargar(c, cu)
        validos = set(plantilla.DATOS) | set(plantilla.RESULTADOS) | {""} | \
            {f"eval:{e['id']}" for co in reg["componentes"] for e in co["evaluaciones"]} | {f"prom:{co['id']}" for co in reg["componentes"]}
        nuevos = {x.get("col"): (x.get("uso") or "") for x in b.get("columnas") or []}
        for col in cfg["columnas"]:
            if col["col"] in nuevos:
                if nuevos[col["col"]] not in validos:
                    raise HTTPException(422, f"Uso no válido para la columna {col['col']}.")
                col["uso"] = nuevos[col["col"]]
        inicio = int(b.get("fila_inicio") or cfg["fila_inicio"])
        if inicio <= cfg["fila_encabezado"]:
            raise HTTPException(422, "Los alumnos deben empezar debajo de la fila de encabezados.")
        cfg["fila_inicio"] = inicio
        from openpyxl import load_workbook
        cfg["capacidad"] = plantilla.capacidad(load_workbook(_ruta(cu))[cfg["hoja"]], cfg)[0]
        c.execute("UPDATE curso SET plantilla = %s WHERE id = %s", (Jsonb(cfg), curso_id))
        return cargar(c, curso_propio(c, curso_id, did))

    # El formato guardado, vacío (si vino de PDF o Word, es el Excel que se armó)
    @r.get("/{curso_id}/registro/plantilla.xlsx")
    def bajar_plantilla(curso_id: int, t: str = "", c=Depends(get_db)):
        cu = curso_propio(c, curso_id, docente_actual(f"Bearer {t}"))
        if not cu["plantilla_ruta"] or not _ruta(cu).exists():
            raise HTTPException(404, "Este curso no tiene formato propio.")
        nombre = re.sub(r"\.(xlsx|xlsm|pdf|docx)$", "", cu["plantilla_nombre"] or "formato", flags=re.I)
        ascii_ = re.sub(r"[^\w-]+", "_", nombre).encode("ascii", "ignore").decode().strip("_") or "formato"
        return Response(_ruta(cu).read_bytes(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="{ascii_}.xlsx"; '
                                                        f"filename*=UTF-8''{quote(nombre + '.xlsx')}"})

    @r.delete("/{curso_id}/registro/plantilla")
    def quitar_plantilla(curso_id: int, did: int = Depends(docente_actual), c=Depends(get_db)):
        cu = curso_propio(c, curso_id, did)
        if cu["plantilla_ruta"]:
            _ruta(cu).unlink(missing_ok=True)
        c.execute("UPDATE curso SET plantilla_nombre = NULL, plantilla_ruta = NULL, plantilla = NULL WHERE id = %s", (curso_id,))
        return cargar(c, curso_propio(c, curso_id, did))

    # ---- Pestaña «Descargar notas»: demostración y formato de ejemplo
    # Completa el registro con datos inventados (las notas de trabajos calificados son reales)
    @r.post("/{curso_id}/registro/demo")
    def demo(curso_id: int, did: int = Depends(docente_actual), c=Depends(get_db)):
        curso_propio(c, curso_id, did)
        with c.transaccion():
            info = notas_demo.llenar_demo(c, curso_id, sincronizar_alumnos)
        return {**cargar(c, curso_propio(c, curso_id, did)), "demo": info}

    @r.delete("/{curso_id}/registro/demo")
    def quitar_demo(curso_id: int, did: int = Depends(docente_actual), c=Depends(get_db)):
        curso_propio(c, curso_id, did)
        with c.transaccion():
            info = notas_demo.quitar_demo(c, curso_id)
        return {**cargar(c, curso_propio(c, curso_id, did)), "demo": info}

    @r.get("/{curso_id}/registro/formato-ejemplo.xlsx")
    def formato_ejemplo(curso_id: int, t: str = "", c=Depends(get_db)):
        curso_propio(c, curso_id, docente_actual(f"Bearer {t}"))
        return Response(notas_demo.formato_ejemplo(), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": 'attachment; filename="formato_listado_de_notas.xlsx"'})

    # Usa el formato de ejemplo (Listado de notas) como si el docente lo hubiera subido
    @r.post("/{curso_id}/registro/plantilla/ejemplo")
    def usar_ejemplo(curso_id: int, did: int = Depends(docente_actual), c=Depends(get_db)):
        cu = curso_propio(c, curso_id, did)
        PLANTILLAS.mkdir(parents=True, exist_ok=True)
        destino = PLANTILLAS / f"curso_{curso_id}.xlsx"
        destino.write_bytes(notas_demo.formato_ejemplo())
        cfg = plantilla.detectar(destino, cargar(c, cu))
        c.execute("UPDATE curso SET plantilla_nombre = %s, plantilla_ruta = %s, plantilla = %s WHERE id = %s",
                  ("formato_listado_de_notas.xlsx", str(destino.relative_to(PLANTILLAS.parent.parent)), Jsonb(cfg), curso_id))
        return cargar(c, curso_propio(c, curso_id, did))

    # formato=plantilla (por defecto si el docente subió su Excel) o estandar
    @r.get("/{curso_id}/registro.xlsx")
    def descargar(curso_id: int, t: str = "", formato: str = "", c=Depends(get_db)):
        did = docente_actual(f"Bearer {t}")
        cu = curso_propio(c, curso_id, did)
        d = cargar(c, cu)
        docente = c.execute("SELECT nombres FROM docente WHERE id = %s", (did,)).fetchone()["nombres"]
        nombre = re.sub(r"[^\w]+", "_", cu["nombre"]).strip("_")[:50] or "curso"
        ascii_ = nombre.encode("ascii", "ignore").decode() or "curso"
        if d["plantilla"] and formato != "estandar":
            try:
                datos, _ = plantilla.llenar(_ruta(cu), d["plantilla"], d)
            except ValueError as e:
                raise HTTPException(422, str(e))
        else:
            datos = excel(d, docente)
        return Response(datos, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="registro_{ascii_}.xlsx"; '
                                                        f"filename*=UTF-8''{quote('registro_' + nombre + '.xlsx')}"})
    return r
