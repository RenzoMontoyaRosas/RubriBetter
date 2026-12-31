# Pestaña «Descargar notas»: datos de demostración (marcados como demo) y formato de Excel de ejemplo
import io
import random

from . import ia

# Estructura por defecto: (componente, peso %, evaluaciones | None = tareas del curso)
ESTRUCTURA = [("Examen", 50, ["Examen"]), ("Asistencia", 5, ["Asistencia"]), ("Prueba de entrada", 5, ["Prueba de entrada"]),
              ("Proyecto", 30, ["Proyecto"]), ("Trabajos", 10, None), ("Intervenciones", 0, ["Intervenciones"])]
APELLIDOS = ["QUISPE", "MAMANI", "FLORES", "CONDORI", "HUAMÁN", "RAMOS", "CHÁVEZ", "TORRES", "VARGAS", "MENDOZA", "ROJAS",
             "PAREDES", "SALAS", "ZEGARRA", "DELGADO", "CÁCERES", "VALDIVIA", "MEDINA", "LLERENA", "BELLIDO", "PINTO", "RIVERA"]
NOMBRES = ["LUIS ALBERTO", "MARÍA FERNANDA", "JOSÉ CARLOS", "ANA LUCÍA", "DIEGO ALONSO", "CAMILA", "RENZO", "VALERIA",
           "SEBASTIÁN", "DANIELA", "ALEJANDRO", "XIMENA", "FABRICIO", "ANDREA", "GONZALO", "MILAGROS", "ADRIÁN", "LUCÍA"]
TOTAL_ALUMNOS = 13          # como el Listado de Notas de ejemplo


# (mínimo, máximo, paso) de la nota inventada según lo que se evalúa
def _rango(nombre: str, de_tarea: bool):
    n = ia._norm(nombre)
    if de_tarea:
        return 10, 20, 0.5
    for clave, r in (("interv", (0, 3, 1)), ("asist", (10, 20, 2.5)), ("entrada", (8, 12, 1)), ("diagnost", (8, 12, 1)),
                     ("proyect", (12, 17, 1)), ("examen", (12, 20, 0.25)), ("parcial", (11, 19, 0.25)), ("final", (11, 19, 0.25))):
        if clave in n:
            return r
    return 11, 19, 0.5


def _nota(rnd: random.Random, lo, hi, paso) -> float:
    pasos = int(round((hi - lo) / paso))
    return round(lo + rnd.randint(0, pasos) * paso, 2)


def _codigo(rnd: random.Random, usados: set) -> str:
    while True:
        cod = f"{rnd.choice((2022, 2023, 2023, 2024))}{rnd.randint(200000, 899999)}"
        if cod not in usados:
            usados.add(cod)
            return cod


# Completa el registro del curso con datos inventados (las notas de trabajos calificados no se tocan)
def llenar_demo(c, curso_id: int, sincronizar) -> dict:
    rnd = random.Random()
    sincronizar(c, curso_id)
    creada = False
    if not c.execute("SELECT 1 FROM componente WHERE curso_id = %s", (curso_id,)).fetchone():
        tareas = c.execute("SELECT id, titulo FROM tarea WHERE curso_id = %s ORDER BY id", (curso_id,)).fetchall()
        for i, (nombre, peso, evs) in enumerate(ESTRUCTURA, 1):
            cid = c.execute("INSERT INTO componente (curso_id, orden, nombre, peso) VALUES (%s,%s,%s,%s) RETURNING id",
                            (curso_id, i, nombre, peso)).fetchone()["id"]
            if evs is None:
                usadas = {r["tarea_id"] for r in c.execute("""SELECT ev.tarea_id FROM evaluacion ev JOIN componente co
                            ON co.id = ev.componente_id WHERE co.curso_id = %s AND ev.tarea_id IS NOT NULL""", (curso_id,)).fetchall()}
                for j, t in enumerate([t for t in tareas if t["id"] not in usadas], 1):
                    c.execute("INSERT INTO evaluacion (componente_id, orden, nombre, peso, tarea_id) VALUES (%s,%s,%s,1,%s)",
                              (cid, j, t["titulo"][:80], t["id"]))
                if not tareas:
                    c.execute("INSERT INTO evaluacion (componente_id, orden, nombre, peso) VALUES (%s,1,'Trabajo 1',1)", (cid,))
            else:
                for j, ev in enumerate(evs, 1):
                    c.execute("INSERT INTO evaluacion (componente_id, orden, nombre, peso) VALUES (%s,%s,%s,1)", (cid, j, ev))
        creada = True

    usados = {r["codigo"] for r in c.execute("SELECT codigo FROM alumno WHERE codigo IS NOT NULL").fetchall()}
    alumnos = c.execute("SELECT id, codigo FROM alumno WHERE curso_id = %s ORDER BY id", (curso_id,)).fetchall()
    codigos = 0
    for a in alumnos:                                      # los alumnos de los trabajos: código inventado si no tienen
        if not a["codigo"]:
            c.execute("UPDATE alumno SET codigo = %s WHERE id = %s", (_codigo(rnd, usados), a["id"]))
            codigos += 1
    nuevos = max(0, TOTAL_ALUMNOS - len(alumnos))
    for _ in range(nuevos):
        nombre = f"{rnd.choice(APELLIDOS)} {rnd.choice(APELLIDOS)}, {rnd.choice(NOMBRES)}"
        c.execute("INSERT INTO alumno (curso_id, codigo, nombres, demo) VALUES (%s,%s,%s,TRUE)", (curso_id, _codigo(rnd, usados), nombre))

    evals = c.execute("""SELECT ev.id, ev.nombre, ev.tarea_id FROM evaluacion ev JOIN componente co ON co.id = ev.componente_id
                          WHERE co.curso_id = %s""", (curso_id,)).fetchall()
    alumnos = c.execute("SELECT id, demo FROM alumno WHERE curso_id = %s ORDER BY id", (curso_id,)).fetchall()
    ya = {(n["evaluacion_id"], n["alumno_id"]) for n in c.execute(
        "SELECT n.evaluacion_id, n.alumno_id FROM nota n JOIN alumno a ON a.id = n.alumno_id WHERE a.curso_id = %s", (curso_id,)).fetchall()}
    demos = [a["id"] for a in alumnos if a["demo"]]
    nsp = set(rnd.sample(demos, min(2, len(demos) // 5))) if demos else set()     # «no se presentó» (como en el listado)
    filas = []
    for a in alumnos:
        for e in evals:
            if (e["id"], a["id"]) in ya:
                continue
            if e["tarea_id"] and not a["demo"]:
                continue                                    # los trabajos de alumnos reales: solo la nota real (o vacío)
            n = ia._norm(e["nombre"])
            if a["id"] in nsp and ("examen" in n or "proyect" in n or e["tarea_id"]):
                continue
            if a["id"] in nsp and "asist" in n:
                filas.append((e["id"], a["id"], rnd.choice((2.5, 5.0))))
                continue
            if e["tarea_id"] and rnd.random() < 0.12:      # algún trabajo no entregado
                continue
            filas.append((e["id"], a["id"], _nota(rnd, *_rango(e["nombre"], bool(e["tarea_id"])))))
    with c.cursor() as cur:
        cur.executemany("INSERT INTO nota (evaluacion_id, alumno_id, valor, demo) VALUES (%s,%s,%s,TRUE)", filas)
    c.execute("UPDATE curso SET vacias_cero = TRUE, redondear = TRUE WHERE id = %s", (curso_id,))
    return {"estructura_creada": creada, "alumnos_nuevos": nuevos, "codigos_inventados": codigos, "notas_inventadas": len(filas)}


def quitar_demo(c, curso_id: int) -> dict:
    n = c.execute("""DELETE FROM nota n USING alumno a WHERE a.id = n.alumno_id AND a.curso_id = %s AND n.demo""", (curso_id,)).rowcount
    a = c.execute("""DELETE FROM alumno a WHERE a.curso_id = %s AND a.demo
                     AND NOT EXISTS (SELECT 1 FROM entrega e WHERE e.alumno_id = a.id)""", (curso_id,)).rowcount
    return {"alumnos_quitados": a, "notas_quitadas": n}


# Excel como el «Listado de Notas»: fila de pesos en verde, encabezados, 15 filas y fórmulas propias en la 1.ª
def formato_ejemplo() -> bytes:
    from openpyxl import Workbook
    from openpyxl.formatting.rule import FormulaRule
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    wb = Workbook()
    ws = wb.active
    ws.title = "Listado de Notas"
    f, fb = Font(name="Calibri", size=10), Font(name="Calibri", size=10, bold=True)
    verde, rojo = PatternFill("solid", fgColor="92D050"), PatternFill("solid", fgColor="FF0000")
    lin = Side(style="thin", color="000000")
    caja = Border(left=lin, right=lin, top=lin, bottom=lin)
    centro = Alignment(horizontal="center", vertical="center")
    cab = ["CODIGO", "Examen", "Examen + Intervención", "Asistencia", "Prueba Entrada", "Proyecto", "Trabajos",
           "Intervenciones", "Nota I Fase"]
    anchos = [13, 9, 21, 12, 15, 11, 11, 15, 12]
    pesos = {"C": 0.5, "D": 0.05, "E": 0.05, "F": 0.3, "G": 0.1}
    for i, (t, w) in enumerate(zip(cab, anchos)):
        col = chr(65 + i)
        ws.column_dimensions[col].width = w
        c2 = ws[f"{col}2"]
        c2.value, c2.font, c2.alignment, c2.border = t, fb, centro, caja
        if col in pesos or col == "H":
            c1 = ws[f"{col}1"]
            c1.value, c1.fill, c1.font, c1.alignment, c1.border = pesos.get(col), verde, fb, centro, caja
    ws["A1"].border = Border(left=lin)
    for r in range(3, 18):
        for i in range(9):
            cel = ws.cell(r, i + 1)
            cel.font, cel.border = f, caja
            cel.alignment = Alignment(horizontal="left" if i == 0 else "center", vertical="center")
    # Fórmulas propias de la plantilla (se copian a cada alumno al llenarla)
    ws["C3"] = '=IF(A3="","",IF(B3="","NSP",MIN(20,ROUND(B3+N(H3),0))))'
    ws["I3"] = '=IF(A3="","",IF(B3="","NSP",ROUND(N(B3)*$C$1+N(D3)*$D$1+N(E3)*$E$1+N(F3)*$F$1+N(G3)*$G$1,0)))'
    # Fila en rojo cuando el alumno no rindió el examen (NSP)
    ws.conditional_formatting.add("A3:I400", FormulaRule(formula=['AND($A3<>"",$B3="")'], fill=rojo, font=Font(color="7F0000")))
    ws.freeze_panes = "B3"
    ws.page_setup.paperSize, ws.page_setup.orientation = ws.PAPERSIZE_A4, "portrait"
    ws.print_options.horizontalCentered = True
    ws.sheet_properties.pageSetUpPr.fitToPage = True          # todo el ancho en una hoja A4
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
