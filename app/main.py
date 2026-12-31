# Rúbricas con IA: API (FastAPI) + web; se abre con iniciar.bat en http://localhost:8002
import base64
import csv
import hashlib
import hmac
import io
import json
import os
import queue
import re
import secrets
import sqlite3
import sys
import threading
import time
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from urllib.parse import quote

RAIZ = Path(__file__).resolve().parents[1]
# Carga .env antes de importar los módulos de la app (leen variables de entorno al importarse)
for _l in (RAIZ / ".env").read_text(encoding="utf-8-sig").splitlines() if (RAIZ / ".env").exists() else []:
    if "=" in _l and not _l.lstrip().startswith("#"):
        _k, _v = _l.split("=", 1)
        os.environ.setdefault(_k.strip(), _v.strip())
if __package__ in (None, ""):          # ejecutado como script (botón Run / python app/main.py)
    sys.path.insert(0, str(RAIZ))
    __package__ = "app"

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import autoria, bd, documento, ia, word
from . import registro as registro_notas  # main.py ya tiene una función «registro»

SECRETO = os.getenv("SECRETO", "cambia-esto").encode()
UPLOADS = RAIZ / "uploads"
EXT_TRABAJO = {".pdf", ".docx"}

# ---- Base de datos (Excel, ver app/bd.py)
_BASE: bd.BaseExcel | None = None
_BASE_LOCK = threading.Lock()


# Base de datos (base_de_datos/rubricas_ia.xlsx), cargada la primera vez que se usa
def base() -> bd.BaseExcel:
    global _BASE
    with _BASE_LOCK:
        if _BASE is None:
            _BASE = bd.BaseExcel("rubricas_ia", bd.CARPETA / "schema.sql")
        return _BASE


# Conexión que al terminar guarda el Excel si algo cambió
@contextmanager
def conexion():
    with bd.conexion_de(base()) as c:
        yield c


def get_db():
    with conexion() as c:
        yield c


# Carga la base y agrega un docente de prueba si no hay ninguno
def asegurar_bd() -> None:
    with conexion() as c:
        if not c.execute("SELECT 1 FROM docente LIMIT 1").fetchone():
            c.execute("INSERT INTO docente (nombres, correo, clave_hash) VALUES (%s,%s,%s)",
                      ("Docente de prueba", "docente@ucsm.edu.pe", hash_clave("docente123")))
            print("→ Docente de prueba: docente@ucsm.edu.pe / docente123")


# ---- Sesión del docente
def hash_clave(clave: str) -> str:
    sal = secrets.token_hex(8)
    return f"{sal}${hashlib.pbkdf2_hmac('sha256', clave.encode(), sal.encode(), 120_000).hex()}"


def clave_ok(clave: str, guardado: str) -> bool:
    sal, h = guardado.split("$", 1)
    return hmac.compare_digest(hashlib.pbkdf2_hmac("sha256", clave.encode(), sal.encode(), 120_000).hex(), h)


def crear_token(docente_id: int) -> str:
    cuerpo = f"{docente_id}.{int(time.time()) + 7 * 86400}"
    firma = hmac.new(SECRETO, cuerpo.encode(), hashlib.sha256).hexdigest()[:32]
    return base64.urlsafe_b64encode(f"{cuerpo}.{firma}".encode()).decode()


def docente_actual(authorization: str = Header(default="")) -> int:
    try:
        did, vence, firma = base64.urlsafe_b64decode(authorization.removeprefix("Bearer ").encode()).decode().split(".")
        ok = hmac.compare_digest(firma, hmac.new(SECRETO, f"{did}.{vence}".encode(), hashlib.sha256).hexdigest()[:32])
        if ok and int(vence) > time.time():
            return int(did)
    except Exception:  # token mal formado
        pass
    raise HTTPException(401, "Inicia sesión otra vez.")


# ---- Utilidades
def tarea_propia(c, tarea_id: int, did: int) -> dict:
    t = c.execute("""SELECT t.*, cu.nombre AS curso FROM tarea t JOIN curso cu ON cu.id = t.curso_id
                      WHERE t.id = %s AND cu.docente_id = %s""", (tarea_id, did)).fetchone()
    if not t:
        raise HTTPException(404, "Tarea no encontrada.")
    return t


def entrega_propia(c, entrega_id: int, did: int) -> dict:
    e = c.execute("""SELECT e.* FROM entrega e JOIN tarea t ON t.id = e.tarea_id JOIN curso cu ON cu.id = t.curso_id
                      WHERE e.id = %s AND cu.docente_id = %s""", (entrega_id, did)).fetchone()
    if not e:
        raise HTTPException(404, "Entrega no encontrada.")
    return e


def cargar_rubrica(c, tarea_id: int) -> dict | None:
    r = c.execute("SELECT * FROM rubrica WHERE tarea_id = %s", (tarea_id,)).fetchone()
    if not r:
        return None
    r["criterios"] = c.execute("SELECT * FROM criterio WHERE rubrica_id = %s ORDER BY orden", (r["id"],)).fetchall()
    niveles = c.execute("""SELECT n.* FROM nivel n JOIN criterio cr ON cr.id = n.criterio_id
                            WHERE cr.rubrica_id = %s ORDER BY n.orden""", (r["id"],)).fetchall()
    for cr in r["criterios"]:
        cr["niveles"] = [n for n in niveles if n["criterio_id"] == cr["id"]]
    return r


def guardar_criterios(c, rubrica_id: int, criterios: list[dict]) -> None:
    with c.transaccion():
        _guardar_criterios(c, rubrica_id, criterios)


def _guardar_criterios(c, rubrica_id: int, criterios: list[dict]) -> None:
    c.execute("DELETE FROM criterio WHERE rubrica_id = %s", (rubrica_id,))
    for i, cr in enumerate(criterios, 1):
        cid = c.execute("""INSERT INTO criterio (rubrica_id, orden, nombre, descripcion, peso)
                           VALUES (%s,%s,%s,%s,%s) RETURNING id""",
                        (rubrica_id, i, cr["nombre"], cr["descripcion"], cr["peso"])).fetchone()["id"]
        for j, n in enumerate(cr["niveles"], 1):
            c.execute("INSERT INTO nivel (criterio_id, orden, nombre, proporcion, descriptor) VALUES (%s,%s,%s,%s,%s)",
                      (cid, j, n["nombre"], n["proporcion"], n["descriptor"]))


# Nota = Σ peso% × puntaje máximo × proporción del nivel elegido
def recalcular_nota(c, calif_id: int) -> None:
    c.execute("""UPDATE calificacion ca SET actualizado = now(), nota = (
                   SELECT ROUND(SUM(cr.peso / 100 * r.puntaje_max * n.proporcion), 2)
                     FROM calificacion_detalle d JOIN criterio cr ON cr.id = d.criterio_id
                     JOIN nivel n ON n.id = d.nivel_id JOIN rubrica r ON r.id = ca.rubrica_id
                    WHERE d.calificacion_id = ca.id)
                 WHERE ca.id = %s""", (calif_id,))


async def guardar_archivo(archivo: UploadFile, carpeta: str, exts: set[str]) -> Path:
    ext = Path(archivo.filename or "").suffix.lower()
    if ext not in exts:
        raise HTTPException(400, f"Formato no permitido. Usa: {', '.join(sorted(exts))}.")
    nombre = re.sub(r'[\\/:*?"<>|]+', "_", Path(archivo.filename).name)
    destino = UPLOADS / carpeta / f"{int(time.time() * 1000)}_{nombre}"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(await archivo.read())
    return destino


# ---- API
@asynccontextmanager
async def _inicio(_: FastAPI):
    asegurar_bd()
    print(f"→ IA: {ia.modelo_activo()}")
    yield
    base().guardar_si_hace_falta()          # al cerrar la app: lo último que cambió queda en el Excel


app = FastAPI(title="Rúbricas con IA", version="1.0", lifespan=_inicio)
API = "/api"


class Registro(BaseModel):
    nombres: str = Field(min_length=3, max_length=150)
    correo: str = Field(min_length=5, max_length=150)
    clave: str = Field(min_length=6, max_length=100)


class Login(BaseModel):
    correo: str
    clave: str


@app.post(f"{API}/registro")
def registro(b: Registro, c=Depends(get_db)):
    correo = b.correo.strip().lower()
    if c.execute("SELECT 1 FROM docente WHERE correo = %s", (correo,)).fetchone():
        raise HTTPException(409, "Ya existe una cuenta con ese correo.")
    d = c.execute("INSERT INTO docente (nombres, correo, clave_hash) VALUES (%s,%s,%s) RETURNING id, nombres, correo",
                  (b.nombres.strip(), correo, hash_clave(b.clave))).fetchone()
    return {"token": crear_token(d["id"]), "docente": d}


@app.post(f"{API}/login")
def login(b: Login, c=Depends(get_db)):
    d = c.execute("SELECT * FROM docente WHERE correo = %s", (b.correo.strip().lower(),)).fetchone()
    if not d or not clave_ok(b.clave, d["clave_hash"]):
        raise HTTPException(401, "Correo o contraseña incorrectos.")
    return {"token": crear_token(d["id"]), "docente": {"id": d["id"], "nombres": d["nombres"], "correo": d["correo"]}}


@app.get(f"{API}/estado")
def estado():
    return {"ia": ia.modelo_activo()}


# ---- Cursos y tareas
class CursoIn(BaseModel):
    nombre: str = Field(min_length=2, max_length=150)
    codigo: str | None = Field(default=None, max_length=30)
    periodo: str | None = Field(default=None, max_length=20)


@app.get(f"{API}/cursos")
def cursos(did: int = Depends(docente_actual), c=Depends(get_db)):
    return c.execute("""SELECT cu.*, (SELECT COUNT(*) FROM tarea t WHERE t.curso_id = cu.id) AS tareas
                          FROM curso cu WHERE cu.docente_id = %s ORDER BY cu.creado""", (did,)).fetchall()


@app.post(f"{API}/cursos", status_code=201)
def crear_curso(b: CursoIn, did: int = Depends(docente_actual), c=Depends(get_db)):
    return c.execute("INSERT INTO curso (docente_id, nombre, codigo, periodo) VALUES (%s,%s,%s,%s) RETURNING *",
                     (did, b.nombre.strip(), b.codigo, b.periodo)).fetchone()


# Borra tareas con sus trabajos, calificaciones, rúbrica y archivos subidos (guía y trabajos)
def _borrar_tareas(c, where: str, valor: int) -> None:
    rutas = [r["ruta"] for r in c.execute(f"""SELECT e.archivo_ruta AS ruta FROM entrega e JOIN tarea t ON t.id = e.tarea_id WHERE {where}
                                              UNION ALL SELECT t.guia_ruta FROM tarea t WHERE {where} AND t.guia_ruta IS NOT NULL""",
                                          (valor, valor)).fetchall()]
    with c.transaccion():
        c.execute(f"DELETE FROM entrega e USING tarea t WHERE t.id = e.tarea_id AND {where}", (valor,))
        c.execute(f"DELETE FROM tarea t WHERE {where}", (valor,))
    for ruta in rutas:
        try:
            (RAIZ / ruta).unlink(missing_ok=True)
        except OSError:
            pass                                    # un archivo abierto en otro programa no impide borrar la tarea


@app.delete(f"{API}/cursos/{{curso_id}}")
def borrar_curso(curso_id: int, did: int = Depends(docente_actual), c=Depends(get_db)):
    cu = c.execute("SELECT plantilla_ruta FROM curso WHERE id = %s AND docente_id = %s", (curso_id, did)).fetchone()
    if cu:
        _borrar_tareas(c, "t.curso_id = %s", curso_id)
        c.execute("DELETE FROM curso WHERE id = %s AND docente_id = %s", (curso_id, did))
        if cu["plantilla_ruta"]:                    # su formato de Excel propio (uploads/plantillas)
            (RAIZ / cu["plantilla_ruta"]).unlink(missing_ok=True)
    return {"ok": True}


@app.get(f"{API}/cursos/{{curso_id}}/tareas")
def tareas(curso_id: int, did: int = Depends(docente_actual), c=Depends(get_db)):
    return c.execute("""
        SELECT t.id, t.titulo, t.guia_nombre, t.creado, r.estado AS rubrica,
               (SELECT COUNT(*) FROM entrega e WHERE e.tarea_id = t.id) AS entregas,
               (SELECT COUNT(*) FROM entrega e JOIN calificacion ca ON ca.entrega_id = e.id
                 WHERE e.tarea_id = t.id AND ca.estado = 'CONFIRMADA') AS confirmadas
          FROM tarea t JOIN curso cu ON cu.id = t.curso_id LEFT JOIN rubrica r ON r.tarea_id = t.id
         WHERE t.curso_id = %s AND cu.docente_id = %s ORDER BY t.creado DESC""", (curso_id, did)).fetchall()


@app.post(f"{API}/cursos/{{curso_id}}/tareas", status_code=201)
async def crear_tarea(curso_id: int, titulo: str = Form(""), guia: UploadFile | None = File(None),
                      did: int = Depends(docente_actual), c=Depends(get_db)):
    if not c.execute("SELECT 1 FROM curso WHERE id = %s AND docente_id = %s", (curso_id, did)).fetchone():
        raise HTTPException(404, "Curso no encontrado.")
    if not titulo.strip() and not (guia and guia.filename):
        raise HTTPException(400, "Sube la guía en PDF: el título de la tarea se toma de ella.")
    t = c.execute("INSERT INTO tarea (curso_id, titulo) VALUES (%s,%s) RETURNING id",
                  (curso_id, titulo.strip()[:200] or "Nueva tarea")).fetchone()
    if guia and guia.filename:
        try:
            await _guardar_guia(c, t["id"], guia)
        except HTTPException:                       # si la guía no sirve, no queda una tarea a medias
            c.execute("DELETE FROM tarea WHERE id = %s", (t["id"],))
            raise
        if not titulo.strip():                      # el título sale de la guía (la IA lee su encabezado)
            g = c.execute("SELECT guia_texto FROM tarea WHERE id = %s", (t["id"],)).fetchone()
            nuevo = (await run_in_threadpool(ia.titulo_guia, g["guia_texto"] or "", guia.filename))[:200]
            c.execute("UPDATE tarea SET titulo = %s WHERE id = %s", (nuevo, t["id"]))
            t["titulo"] = nuevo
    return t


async def _guardar_guia(c, tarea_id: int, guia: UploadFile) -> dict:
    ruta = await guardar_archivo(guia, "guias", {".pdf"})
    try:
        texto, paginas = ia.extraer_texto(ruta)
    except Exception:
        raise HTTPException(400, "No se pudo leer el PDF (¿está dañado o protegido?).")
    c.execute("UPDATE tarea SET guia_nombre=%s, guia_ruta=%s, guia_texto=%s, guia_paginas=%s WHERE id=%s",
              (guia.filename, str(ruta.relative_to(RAIZ)), texto, paginas, tarea_id))
    return {"paginas": paginas, "palabras": len(texto.split())}


@app.get(f"{API}/tareas/{{tarea_id}}")
def tarea(tarea_id: int, did: int = Depends(docente_actual), c=Depends(get_db)):
    t = tarea_propia(c, tarea_id, did)
    t["guia_palabras"] = len((t.pop("guia_texto") or "").split())
    t["rubrica"] = cargar_rubrica(c, tarea_id)
    return t


EXIGENCIA = "^(ALTO|BAJO|MUY_ALTO|MODERADO)$"   # solo Alto y Bajo; los otros 2 se aceptan por compatibilidad


class TareaIn(BaseModel):
    exigencia: str = Field(pattern=EXIGENCIA)


# Nivel de exigencia con que la IA califica los trabajos de esta tarea
@app.patch(f"{API}/tareas/{{tarea_id}}")
def editar_tarea(tarea_id: int, b: TareaIn, did: int = Depends(docente_actual), c=Depends(get_db)):
    tarea_propia(c, tarea_id, did)
    exigencia = ia.normalizar_exigencia(b.exigencia)
    c.execute("UPDATE tarea SET exigencia = %s WHERE id = %s", (exigencia, tarea_id))
    return {"ok": True, "exigencia": exigencia}


@app.delete(f"{API}/tareas/{{tarea_id}}")
def borrar_tarea(tarea_id: int, did: int = Depends(docente_actual), c=Depends(get_db)):
    tarea_propia(c, tarea_id, did)
    _borrar_tareas(c, "t.id = %s", tarea_id)
    return {"ok": True}


@app.post(f"{API}/tareas/{{tarea_id}}/guia")
async def subir_guia(tarea_id: int, guia: UploadFile = File(...), did: int = Depends(docente_actual), c=Depends(get_db)):
    tarea_propia(c, tarea_id, did)
    return await _guardar_guia(c, tarea_id, guia)


# Visor del PDF (el token va en la URL porque lo abre un <iframe>)
@app.get(f"{API}/tareas/{{tarea_id}}/guia")
def ver_guia(tarea_id: int, t: str = "", c=Depends(get_db)):
    tr = tarea_propia(c, tarea_id, docente_actual(f"Bearer {t}"))
    if not tr["guia_ruta"]:
        raise HTTPException(404, "La tarea no tiene guía.")
    return FileResponse(RAIZ / tr["guia_ruta"], media_type="application/pdf")


# ---- Rúbrica
class GenerarIn(BaseModel):
    instrucciones: str = ""
    modo: str = Field(default="texto", pattern="^(texto|imagenes)$")   # texto = optimizado · imagenes = normal
    n_criterios: int = Field(default=4, ge=2, le=8)


class NivelIn(BaseModel):
    nombre: str = Field(min_length=1, max_length=60)
    proporcion: float = Field(ge=0, le=1)
    descriptor: str = ""


class CriterioIn(BaseModel):
    nombre: str = Field(min_length=1, max_length=180)
    descripcion: str = ""
    peso: float = Field(gt=0, le=100)
    niveles: list[NivelIn] = Field(min_length=2, max_length=6)


class RubricaIn(BaseModel):
    criterios: list[CriterioIn] = Field(min_length=1, max_length=10)


# Lee el archivo completo (texto, tablas e imágenes si se piden); si falla, usa el texto guardado
def leer_documento(ruta_rel: str | None, texto_guardado: str | None, con_imagenes: bool) -> documento.Documento:
    try:
        if not ruta_rel:
            raise FileNotFoundError
        return documento.leer(RAIZ / ruta_rel, con_imagenes)
    except documento.FaltaPyMuPDF as e:
        raise HTTPException(500, str(e))
    except Exception:
        return documento.desde_texto(texto_guardado or "")


def _rubrica_editable(c, tarea_id: int) -> dict:
    r = c.execute("SELECT * FROM rubrica WHERE tarea_id = %s", (tarea_id,)).fetchone()
    if r and r["estado"] == "PUBLICADA":
        raise HTTPException(409, "La rúbrica está publicada. Despublícala para editarla.")
    return r


# La IA propone la rúbrica desde la guía completa y se guarda como BORRADOR (modo texto o imágenes)
@app.post(f"{API}/tareas/{{tarea_id}}/rubrica/generar")
def generar(tarea_id: int, b: GenerarIn, did: int = Depends(docente_actual), c=Depends(get_db)):
    t = tarea_propia(c, tarea_id, did)
    if not t["guia_ruta"]:
        raise HTTPException(400, "Primero sube la guía en PDF.")
    r = _rubrica_editable(c, tarea_id)
    doc = leer_documento(t["guia_ruta"], t["guia_texto"], b.modo == "imagenes")
    if b.modo == "texto" and not doc.texto.strip():
        raise HTTPException(400, "La guía no tiene texto seleccionable (¿es escaneada?). Usa «Generar con IA», que lee las imágenes.")
    try:
        criterios, modelo, vistas, info = ia.generar_rubrica(doc, t["titulo"], b.instrucciones, b.n_criterios, b.modo == "imagenes")
    except Exception as e:
        raise HTTPException(502, f"No se pudo generar la rúbrica: {e}")
    if not r:
        r = c.execute("INSERT INTO rubrica (tarea_id) VALUES (%s) RETURNING *", (tarea_id,)).fetchone()
    c.execute("""UPDATE rubrica SET origen='IA', instrucciones=%s, modelo=%s, modo=%s, imagenes_vistas=%s, actualizado=now()
                  WHERE id=%s""", (b.instrucciones, modelo, "IMAGENES" if b.modo == "imagenes" else "TEXTO", vistas, r["id"]))
    guardar_criterios(c, r["id"], criterios)
    return {**cargar_rubrica(c, tarea_id), "analisis": ia.resumen_analisis(info)}


class CriterioIAIn(BaseModel):
    criterio: CriterioIn
    otros: list[str] = []
    indicacion: str = Field(default="", max_length=1000)


# La IA rehace un criterio con el modo de la rúbrica; no se guarda (el docente decide)
@app.post(f"{API}/tareas/{{tarea_id}}/rubrica/criterio")
def regenerar_criterio(tarea_id: int, b: CriterioIAIn, did: int = Depends(docente_actual), c=Depends(get_db)):
    t = tarea_propia(c, tarea_id, did)
    r = _rubrica_editable(c, tarea_id)
    modo = (r or {}).get("modo") or "TEXTO"
    if not t["guia_ruta"]:
        raise HTTPException(400, "Primero sube la guía en PDF.")
    doc = leer_documento(t["guia_ruta"], t["guia_texto"], modo == "IMAGENES")
    try:
        if modo != "IMAGENES" and not doc.texto.strip():
            raise HTTPException(400, "La guía no tiene texto seleccionable: genera la rúbrica con «Generar con IA» (imágenes).")
        nuevo, modelo = ia.regenerar_criterio(doc, t["titulo"], b.criterio.model_dump(), b.otros, b.indicacion, modo == "IMAGENES")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(502, f"No se pudo regenerar el criterio: {e}")
    return {"criterio": nuevo, "modelo": modelo, "modo": modo}


@app.put(f"{API}/tareas/{{tarea_id}}/rubrica")
def editar_rubrica(tarea_id: int, b: RubricaIn, did: int = Depends(docente_actual), c=Depends(get_db)):
    tarea_propia(c, tarea_id, did)
    suma = round(sum(cr.peso for cr in b.criterios), 2)
    malos = [cr.nombre for cr in b.criterios if cr.peso % 5]
    if malos:
        raise HTTPException(422, f"Los pesos deben ser múltiplos de 5 % (revisa: {', '.join(malos)}).")
    if abs(suma - 100) > 0.01:
        raise HTTPException(422, f"Los pesos suman {suma} %: deben sumar 100.")
    r = _rubrica_editable(c, tarea_id) or c.execute(
        "INSERT INTO rubrica (tarea_id, origen) VALUES (%s, 'MANUAL') RETURNING *", (tarea_id,)).fetchone()
    c.execute("UPDATE rubrica SET actualizado = now() WHERE id = %s", (r["id"],))
    guardar_criterios(c, r["id"], [cr.model_dump() for cr in b.criterios])
    return cargar_rubrica(c, tarea_id)


@app.post(f"{API}/tareas/{{tarea_id}}/rubrica/{{accion}}")
def publicar(tarea_id: int, accion: str, did: int = Depends(docente_actual), c=Depends(get_db)):
    tarea_propia(c, tarea_id, did)
    r = cargar_rubrica(c, tarea_id)
    if not r:
        raise HTTPException(404, "Aún no hay rúbrica.")
    if accion == "publicar":
        c.execute("UPDATE rubrica SET estado = 'PUBLICADA', actualizado = now() WHERE id = %s", (r["id"],))
    elif accion == "despublicar":
        if c.execute("SELECT 1 FROM calificacion WHERE rubrica_id = %s", (r["id"],)).fetchone():
            raise HTTPException(409, "Ya hay trabajos calificados con esta rúbrica: no se puede editar.")
        c.execute("UPDATE rubrica SET estado = 'BORRADOR', actualizado = now() WHERE id = %s", (r["id"],))
    else:
        raise HTTPException(404, "Acción no válida.")
    return cargar_rubrica(c, tarea_id)


# ---- Trabajos y notas
@app.get(f"{API}/tareas/{{tarea_id}}/entregas")
def entregas(tarea_id: int, did: int = Depends(docente_actual), c=Depends(get_db)):
    tarea_propia(c, tarea_id, did)
    filas = c.execute("""SELECT e.id, e.estudiante, e.codigo, e.archivo_nombre, e.subido,
                               length(COALESCE(e.texto, '')) AS caracteres, e.deteccion,
                               ca.nota, ca.estado, ca.modelo
                          FROM entrega e LEFT JOIN calificacion ca ON ca.entrega_id = e.id
                         WHERE e.tarea_id = %s ORDER BY e.estudiante""", (tarea_id,)).fetchall()
    for f in filas:   # de la detección de IA solo va a la lista el porcentaje y el nivel
        d = f.pop("deteccion", None)
        d = d if isinstance(d, dict) else {}
        f["ia_pct"], f["ia_nivel"] = d.get("pct_ia"), d.get("nivel")
    return filas


# Sube varios trabajos; el nombre del archivo se usa como nombre del estudiante (editable)
@app.post(f"{API}/tareas/{{tarea_id}}/entregas", status_code=201)
async def subir_entregas(tarea_id: int, archivos: list[UploadFile] = File(...),
                         did: int = Depends(docente_actual), c=Depends(get_db)):
    tarea_propia(c, tarea_id, did)
    nuevos = []
    for a in archivos:
        ruta = await guardar_archivo(a, f"trabajos/tarea_{tarea_id}", EXT_TRABAJO)
        try:
            texto, _ = ia.extraer_texto(ruta)
        except Exception:
            texto = ""
        nombre = re.sub(r"[_\-]+", " ", Path(a.filename).stem).strip().title()[:150] or "Estudiante"
        nuevos.append(c.execute("""INSERT INTO entrega (tarea_id, estudiante, archivo_nombre, archivo_ruta, texto)
                                   VALUES (%s,%s,%s,%s,%s) RETURNING id""",
                                (tarea_id, nombre, a.filename, str(ruta.relative_to(RAIZ)), texto)).fetchone()["id"])
    return {"creadas": nuevos}


class EntregaIn(BaseModel):
    estudiante: str = Field(min_length=1, max_length=150)
    codigo: str | None = Field(default=None, max_length=30)


@app.patch(f"{API}/entregas/{{entrega_id}}")
def editar_entrega(entrega_id: int, b: EntregaIn, did: int = Depends(docente_actual), c=Depends(get_db)):
    entrega_propia(c, entrega_id, did)
    c.execute("UPDATE entrega SET estudiante = %s, codigo = %s, alumno_id = NULL WHERE id = %s",   # se reasocia al alumno
              (b.estudiante.strip(), b.codigo, entrega_id))
    return {"ok": True}


@app.delete(f"{API}/entregas/{{entrega_id}}")
def borrar_entrega(entrega_id: int, did: int = Depends(docente_actual), c=Depends(get_db)):
    e = entrega_propia(c, entrega_id, did)
    c.execute("DELETE FROM entrega WHERE id = %s", (entrega_id,))
    try:                                   # en Windows el archivo puede estar abierto (visor): el trabajo se borra igual
        (RAIZ / e["archivo_ruta"]).unlink(missing_ok=True)
    except OSError:
        pass
    return {"ok": True}


@app.get(f"{API}/entregas/{{entrega_id}}/archivo")
def ver_trabajo(entrega_id: int, t: str = "", c=Depends(get_db)):
    e = entrega_propia(c, entrega_id, docente_actual(f"Bearer {t}"))
    ruta = RAIZ / e["archivo_ruta"]
    pdf = ruta.suffix.lower() == ".pdf"
    return FileResponse(ruta, media_type="application/pdf" if pdf else "application/octet-stream",
                        filename=None if pdf else e["archivo_nombre"])


# Vista fiel de un Word: se convierte UNA vez a PDF con el propio Microsoft Word (o LibreOffice) y queda guardada
VISTAS = RAIZ / "uploads" / "vistas"
_LOCK_VISTA = threading.Lock()
_PS_WORD = (r"$ErrorActionPreference='Stop'; $w = New-Object -ComObject Word.Application; $w.Visible = $false; "
            r"$w.DisplayAlerts = 0; try { $d = $w.Documents.Open($env:RB_ENTRADA, $false, $true); "
            r"$d.ExportAsFixedFormat($env:RB_SALIDA, 17); $d.Close(0) } finally { $w.Quit() }")


def _vista_pdf(ruta: Path) -> Path | None:
    import shutil
    import subprocess
    st = ruta.stat()
    salida = VISTAS / (hashlib.sha1(f"{ruta}|{st.st_mtime_ns}|{st.st_size}".encode()).hexdigest()[:24] + ".pdf")
    if salida.exists():
        return salida
    VISTAS.mkdir(parents=True, exist_ok=True)
    with _LOCK_VISTA:                                  # Word atiende una conversión a la vez
        if salida.exists():
            return salida
        if sys.platform == "win32":
            try:
                subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS_WORD], timeout=120,
                               env={**os.environ, "RB_ENTRADA": str(ruta.resolve()), "RB_SALIDA": str(salida.resolve())},
                               capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except (OSError, subprocess.TimeoutExpired):
                pass
        soffice = shutil.which("soffice") or shutil.which("libreoffice")
        if not salida.exists() and soffice:
            tmp = VISTAS / "tmp"
            try:
                subprocess.run([soffice, "--headless", "--convert-to", "pdf", "--outdir", str(tmp), str(ruta)],
                               timeout=120, capture_output=True)
                hecho = tmp / (ruta.stem + ".pdf")
                if hecho.exists():
                    hecho.replace(salida)
            except (OSError, subprocess.TimeoutExpired):
                pass
    return salida if salida.exists() and salida.stat().st_size > 0 else None


@app.get(f"{API}/entregas/{{entrega_id}}/vista.pdf")
def vista_trabajo(entrega_id: int, t: str = "", c=Depends(get_db)):
    e = entrega_propia(c, entrega_id, docente_actual(f"Bearer {t}"))
    ruta = RAIZ / e["archivo_ruta"]
    if ruta.suffix.lower() == ".pdf":
        return FileResponse(ruta, media_type="application/pdf")
    pdf = _vista_pdf(ruta) if ruta.exists() else None
    if not pdf:
        raise HTTPException(404, "No hay Microsoft Word ni LibreOffice para mostrar el documento tal cual.")
    return FileResponse(pdf, media_type="application/pdf")


def _detalle_calificacion(c, entrega_id: int) -> dict:
    e = c.execute("SELECT id, tarea_id, estudiante, codigo, archivo_nombre, texto, deteccion FROM entrega WHERE id = %s",
                  (entrega_id,)).fetchone()
    e["texto"] = (e["texto"] or "")[:20000]
    e["calificacion"] = c.execute("SELECT * FROM calificacion WHERE entrega_id = %s", (entrega_id,)).fetchone()
    e["detalles"] = c.execute("""SELECT criterio_id, nivel_id, justificacion, fuente FROM calificacion_detalle
                                  WHERE calificacion_id = %s""", (e["calificacion"]["id"],)).fetchall() if e["calificacion"] else []
    return e


@app.get(f"{API}/entregas/{{entrega_id}}/calificacion")
def ver_calificacion(entrega_id: int, did: int = Depends(docente_actual), c=Depends(get_db)):
    entrega_propia(c, entrega_id, did)
    return _detalle_calificacion(c, entrega_id)


def _rubrica_publicada(c, tarea_id: int) -> dict:
    r = cargar_rubrica(c, tarea_id)
    if not r or r["estado"] != "PUBLICADA":
        raise HTTPException(409, "Publica la rúbrica antes de calificar.")
    return r


class CalificarIn(BaseModel):
    modo: str = Field(default="texto", pattern="^(texto|imagenes)$")   # texto = optimizado · imagenes = normal
    exigencia: str | None = Field(default=None, pattern=EXIGENCIA)     # None = la de la tarea


# La IA elige un nivel justificado por criterio (queda en BORRADOR); progreso recibe eventos
def _calificar_con_ia(c, entrega_id: int, did: int, b: CalificarIn | None, progreso=None) -> dict:
    b = b or CalificarIn()
    e = entrega_propia(c, entrega_id, did)
    r = _rubrica_publicada(c, e["tarea_id"])
    prev = c.execute("SELECT estado FROM calificacion WHERE entrega_id = %s", (entrega_id,)).fetchone()
    if prev and prev["estado"] == "CONFIRMADA":
        raise HTTPException(409, "La nota ya fue confirmada.")
    t = c.execute("SELECT guia_ruta, guia_texto, exigencia FROM tarea WHERE id = %s", (e["tarea_id"],)).fetchone()
    exigencia, imagenes = ia.normalizar_exigencia(b.exigencia or t["exigencia"]), b.modo == "imagenes"
    aviso = progreso or (lambda ev: None)
    aviso({"tipo": "inicio", "estudiante": e["estudiante"], "archivo": e["archivo_nombre"], "modo": b.modo,
           "exigencia": exigencia, "modelo": ia.modelo_activo()})
    aviso({"tipo": "paso", "id": "leer", "estado": "en_curso",
           "texto": "Leyendo el documento completo" + (" (texto, tablas e imágenes)" if imagenes else " (texto y tablas)")})
    doc = leer_documento(e["archivo_ruta"], e["texto"], imagenes)
    aviso({"tipo": "paso", "id": "leer", "estado": "listo", "texto": aviso_texto_leer(doc, imagenes),
           "detalle": (doc.texto[:300] + "…") if doc.texto else "(sin texto extraíble)"})
    # Autoría (detectores de IA + metadatos) en paralelo con la calificación; se guarda aunque la calificación falle
    otros = [{"estudiante": o["estudiante"], "metadatos": (o["deteccion"] or {}).get("metadatos")}
             for o in c.execute("SELECT estudiante, deteccion FROM entrega WHERE tarea_id = %s AND id <> %s AND deteccion IS NOT NULL",
                                (e["tarea_id"], entrega_id)).fetchall() if isinstance(o["deteccion"], dict)]
    nombres = autoria.detectores_configurados()
    txt_aut = "Detectores de IA" + (f" ({', '.join(nombres)})" if nombres else " (estimación local por estilo)") + " y metadatos del archivo"
    aut: dict = {}

    previa = e.get("deteccion") if isinstance(e.get("deteccion"), dict) else None
    ya_detectado = bool(previa and any("pct_ia" in d for d in previa.get("detectores") or []))

    def analizar_autoria():
        if ya_detectado:            # Sapling (u otro detector) ya analizó este trabajo: se reusa, no se vuelve a consultar
            aut.update(previa)
            aviso({"tipo": "paso", "id": "autoria", "texto": "Detección de IA: ya analizada antes (se reusa el resultado)",
                   "estado": "listo", "cache": True, "detalle": autoria.resumen(aut)})
            aviso({"tipo": "autoria", "pct_ia": aut.get("pct_ia"), "nivel": aut.get("nivel"), "fuente": aut.get("fuente")})
            return
        aviso({"tipo": "paso", "id": "autoria", "texto": txt_aut, "estado": "en_curso"})
        try:
            aut.update(autoria.analizar(doc, RAIZ / e["archivo_ruta"] if e["archivo_ruta"] else None, otros))
            aviso({"tipo": "paso", "id": "autoria", "texto": txt_aut, "estado": "listo", "detalle": autoria.resumen(aut)})
            aviso({"tipo": "autoria", "pct_ia": aut.get("pct_ia"), "nivel": aut.get("nivel"), "fuente": aut.get("fuente")})
        except Exception as ex:
            aut.update({"error": f"No se pudo analizar la autoría: {str(ex)[:200]}"})
            aviso({"tipo": "paso", "id": "autoria", "texto": txt_aut, "estado": "error", "detalle": aut["error"]})
    hilo_aut = threading.Thread(target=analizar_autoria, daemon=True)
    hilo_aut.start()

    def guardar_autoria():
        hilo_aut.join()
        if aut and not aut.get("error"):
            c.execute("UPDATE entrega SET deteccion = %s WHERE id = %s", (bd.Jsonb(aut), entrega_id))
    requisitos = []
    try:
        if ia.usa_requisitos(exigencia) and ia.palabras_propias(doc) >= ia.MIN_PALABRAS:
            requisitos = ia.requisitos_guia(leer_documento(t["guia_ruta"], t["guia_texto"], False), progreso)
        res, modelo, info = ia.calificar(doc, r, t["guia_texto"] or "", imagenes, exigencia, requisitos, progreso)
    except HTTPException:
        guardar_autoria()
        raise
    except Exception as ex:
        guardar_autoria()
        if "cancelada" in str(ex):
            raise HTTPException(409, "Calificación cancelada. Lo que ya se analizó quedó guardado: al volver a calificar "
                                     "se retoma desde ahí, sin volver a pagarlo.")
        raise HTTPException(502, f"No se pudo calificar con IA: {ex}. Lo que ya se analizó quedó guardado: "
                                 "al volver a calificar se retoma desde ahí, sin volver a pagarlo.")
    guardar_autoria()
    ca = c.execute("""INSERT INTO calificacion (entrega_id, rubrica_id, comentario, modelo, modo, exigencia)
                      VALUES (%s,%s,%s,%s,%s,%s)
                      ON CONFLICT (entrega_id) DO UPDATE SET comentario = EXCLUDED.comentario, modelo = EXCLUDED.modelo,
                             rubrica_id = EXCLUDED.rubrica_id, modo = EXCLUDED.modo, exigencia = EXCLUDED.exigencia
                      RETURNING id""", (entrega_id, r["id"], res["comentario"], modelo,
                                        "IMAGENES" if imagenes else "TEXTO", exigencia)).fetchone()
    c.execute("DELETE FROM calificacion_detalle WHERE calificacion_id = %s", (ca["id"],))
    for cid, d in res["detalles"].items():
        c.execute("""INSERT INTO calificacion_detalle (calificacion_id, criterio_id, nivel_id, justificacion, fuente)
                     VALUES (%s,%s,%s,%s,'IA')""", (ca["id"], cid, d["nivel_id"], d["justificacion"]))
    recalcular_nota(c, ca["id"])
    ia.olvidar_final(info)
    return {**_detalle_calificacion(c, entrega_id), "analisis": ia.resumen_analisis(info)}


def aviso_texto_leer(doc, imagenes: bool) -> str:
    partes = [f"{doc.paginas} páginas" if doc.paginas else f"{len(doc.texto):,} caracteres".replace(",", " ")]
    if imagenes:
        partes.append(f"{len(doc.imagenes)} imagen(es) o gráfico(s) para mirar")
        if doc.omitidas:
            partes.append(f"{doc.omitidas} repetida(s) omitida(s)")
    return "Documento leído: " + ", ".join(partes)


# Califica y responde al final (sin progreso)
@app.post(f"{API}/entregas/{{entrega_id}}/calificar-ia")
def calificar_ia(entrega_id: int, b: CalificarIn | None = None, did: int = Depends(docente_actual), c=Depends(get_db)):
    return _calificar_con_ia(c, entrega_id, did, b)


# Calificaciones en curso por entrega: si se vuelve a pedir la misma (recargar la página, cerrar el panel),
# se engancha a la que ya corre en vez de lanzar otra y pagar dos veces
_EN_CURSO: dict[int, dict] = {}
_EN_CURSO_LOCK = threading.Lock()


# Como calificar-ia, pero envía el progreso en vivo (una línea JSON por evento)
@app.post(f"{API}/entregas/{{entrega_id}}/calificar-ia/en-vivo")
def calificar_ia_en_vivo(entrega_id: int, b: CalificarIn | None = None, did: int = Depends(docente_actual)):
    return _en_vivo(entrega_id, b, did)


# Cancela la calificación en curso de ese trabajo (se detiene antes del siguiente pedido a la IA)
@app.post(f"{API}/entregas/{{entrega_id}}/calificar-ia/cancelar")
def cancelar_calificacion(entrega_id: int, did: int = Depends(docente_actual)):
    with _EN_CURSO_LOCK:
        job = _EN_CURSO.get(entrega_id)
    if job and job["did"] == did:
        job["cancelar"].set()
    return {"ok": bool(job)}


def _en_vivo(entrega_id: int, b, did: int):
    with _EN_CURSO_LOCK:
        job = _EN_CURSO.get(entrega_id)
        nuevo = job is None or job["did"] != did
        if nuevo:
            job = {"did": did, "eventos": [], "fin": False, "cond": threading.Condition(), "cancelar": threading.Event()}
            _EN_CURSO[entrega_id] = job

    def emitir(ev):
        with job["cond"]:
            job["eventos"].append(ev)
            job["cond"].notify_all()

    def trabajar():
        ia.CANCELAR.set(job["cancelar"])           # el botón «Cancelar» corta antes del siguiente pedido a la IA
        try:
            with conexion() as c:                   # conexión propia: sigue aunque se cierre la página
                res = _calificar_con_ia(c, entrega_id, did, b, emitir)
            emitir({"tipo": "fin", "resultado": res})
        except HTTPException as ex:
            emitir({"tipo": "error", "mensaje": ex.detail})
        except Exception as ex:
            emitir({"tipo": "error", "mensaje": f"No se pudo calificar con IA: {ex}"})
        finally:
            with _EN_CURSO_LOCK:
                if _EN_CURSO.get(entrega_id) is job:
                    del _EN_CURSO[entrega_id]
            with job["cond"]:
                job["fin"] = True
                job["cond"].notify_all()

    if nuevo:
        threading.Thread(target=trabajar, daemon=True).start()

    def eventos():
        i = 0
        while True:
            with job["cond"]:
                while i >= len(job["eventos"]) and not job["fin"]:
                    job["cond"].wait()
                nuevos, i = job["eventos"][i:], len(job["eventos"])
                terminado = job["fin"] and i >= len(job["eventos"])
            for ev in nuevos:                       # quien se engancha tarde recibe también lo ya hecho
                yield json.dumps(jsonable_encoder(ev), ensure_ascii=False) + "\n"
            if terminado:
                break
    return StreamingResponse(eventos(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store"})


class DetalleIn(BaseModel):
    criterio_id: int
    nivel_id: int


class CalificacionIn(BaseModel):
    detalles: list[DetalleIn] = []
    quitar: list[int] = []              # criterio_id a deseleccionar (clic sobre el nivel ya elegido)
    comentario: str | None = None
    confirmar: bool = False


# El docente cambia niveles o comentario y, si quiere, confirma la nota
@app.put(f"{API}/entregas/{{entrega_id}}/calificacion")
def ajustar(entrega_id: int, b: CalificacionIn, did: int = Depends(docente_actual), c=Depends(get_db)):
    e = entrega_propia(c, entrega_id, did)
    r = _rubrica_publicada(c, e["tarea_id"])
    ca = c.execute("SELECT * FROM calificacion WHERE entrega_id = %s", (entrega_id,)).fetchone()
    if ca and ca["estado"] == "CONFIRMADA":
        raise HTTPException(409, "La nota ya fue confirmada. Reábrela para cambiarla.")
    if not ca:
        ca = c.execute("INSERT INTO calificacion (entrega_id, rubrica_id) VALUES (%s,%s) RETURNING *",
                       (entrega_id, r["id"])).fetchone()
    validos = {cr["id"]: {n["id"] for n in cr["niveles"]} for cr in r["criterios"]}
    if b.quitar:
        c.execute("DELETE FROM calificacion_detalle WHERE calificacion_id = %s AND criterio_id = ANY(%s)", (ca["id"], b.quitar))
    for d in b.detalles:
        if d.nivel_id not in validos.get(d.criterio_id, set()):
            raise HTTPException(422, "Nivel no válido para ese criterio.")
        c.execute("""INSERT INTO calificacion_detalle (calificacion_id, criterio_id, nivel_id, fuente)
                     VALUES (%s,%s,%s,'DOCENTE')
                     ON CONFLICT (calificacion_id, criterio_id) DO UPDATE
                        SET nivel_id = EXCLUDED.nivel_id,
                            fuente = CASE WHEN calificacion_detalle.nivel_id = EXCLUDED.nivel_id
                                          THEN calificacion_detalle.fuente ELSE 'DOCENTE' END""",
                  (ca["id"], d.criterio_id, d.nivel_id))
    if b.comentario is not None:
        c.execute("UPDATE calificacion SET comentario = %s WHERE id = %s", (b.comentario.strip(), ca["id"]))
    recalcular_nota(c, ca["id"])
    if b.confirmar:
        n = c.execute("SELECT COUNT(*) AS n FROM calificacion_detalle WHERE calificacion_id = %s", (ca["id"],)).fetchone()["n"]
        if n < len(validos):
            raise HTTPException(422, f"Faltan {len(validos) - n} criterio(s) por calificar.")
        c.execute("UPDATE calificacion SET estado = 'CONFIRMADA' WHERE id = %s", (ca["id"],))
    return _detalle_calificacion(c, entrega_id)


@app.post(f"{API}/entregas/{{entrega_id}}/reabrir")
def reabrir(entrega_id: int, did: int = Depends(docente_actual), c=Depends(get_db)):
    entrega_propia(c, entrega_id, did)
    c.execute("UPDATE calificacion SET estado = 'BORRADOR' WHERE entrega_id = %s", (entrega_id,))
    return _detalle_calificacion(c, entrega_id)


# Cabecera Content-Disposition con nombre ASCII y nombre UTF-8 a partir del título de la tarea
def _adjunto(titulo: str, prefijo: str, ext: str) -> dict:
    nombre = re.sub(r"[^\w]+", "_", titulo).strip("_")[:50] or "tarea"
    ascii_ = nombre.encode("ascii", "ignore").decode() or "tarea"
    return {"Content-Disposition": f'attachment; filename="{prefijo}{ascii_}{ext}"; '
                                   f"filename*=UTF-8''{quote(prefijo + nombre + ext)}"}


# Rúbrica en Word (publicada o borrador guardado) para adjuntarla a la guía o imprimirla
@app.get(f"{API}/tareas/{{tarea_id}}/rubrica.docx")
def rubrica_word(tarea_id: int, t: str = "", c=Depends(get_db)):
    tr = tarea_propia(c, tarea_id, docente_actual(f"Bearer {t}"))
    r = cargar_rubrica(c, tarea_id)
    if not r or not r["criterios"]:
        raise HTTPException(404, "Esta tarea aún no tiene rúbrica.")
    docente = c.execute("SELECT d.nombres FROM docente d JOIN curso cu ON cu.docente_id = d.id WHERE cu.id = %s",
                        (tr["curso_id"],)).fetchone()
    datos = word.rubrica_docx(tr["titulo"], r, tr["curso"], docente["nombres"] if docente else "")
    return Response(datos, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers=_adjunto(tr["titulo"], "rubrica_", ".docx"))


# Registro de notas para Excel (separado por ;) con el nivel de cada criterio
@app.get(f"{API}/tareas/{{tarea_id}}/notas.csv")
def notas_csv(tarea_id: int, t: str = "", c=Depends(get_db)):
    tr = tarea_propia(c, tarea_id, docente_actual(f"Bearer {t}"))
    r = cargar_rubrica(c, tarea_id)
    crits = r["criterios"] if r else []
    filas = c.execute("""SELECT e.id, e.estudiante, e.codigo, ca.id AS calif_id, ca.nota, ca.estado
                           FROM entrega e LEFT JOIN calificacion ca ON ca.entrega_id = e.id
                          WHERE e.tarea_id = %s ORDER BY e.estudiante""", (tarea_id,)).fetchall()
    det = {(d["calificacion_id"], d["criterio_id"]): d["nivel"] for d in c.execute("""
        SELECT d.calificacion_id, d.criterio_id, n.nombre AS nivel FROM calificacion_detalle d
          JOIN nivel n ON n.id = d.nivel_id JOIN calificacion ca ON ca.id = d.calificacion_id
          JOIN entrega e ON e.id = ca.entrega_id WHERE e.tarea_id = %s""", (tarea_id,)).fetchall()}
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["Estudiante", "Código", *[f"{cr['nombre']} ({float(cr['peso']):g}%)" for cr in crits], "Nota", "Estado"])
    for f in filas:
        w.writerow([f["estudiante"], f["codigo"] or "", *[det.get((f["calif_id"], cr["id"]), "") for cr in crits],
                    str(f["nota"]).replace(".", ",") if f["nota"] is not None else "", f["estado"] or "SIN CALIFICAR"])
    return Response("﻿" + buf.getvalue(), media_type="text/csv; charset=utf-8", headers=_adjunto(tr["titulo"], "notas_", ".csv"))


# ---- Página web
@app.exception_handler(bd.ErrorBD)
async def sin_bd(_: Request, exc: bd.ErrorBD):
    return JSONResponse(status_code=503, content={"detail": f"Base de datos (Excel): {exc}"})


# Un dato repetido o que no corresponde (UNIQUE, CHECK, clave foránea): mensaje claro en vez de error 500
@app.exception_handler(sqlite3.IntegrityError)
async def dato_invalido(_: Request, exc: sqlite3.IntegrityError):
    return JSONResponse(status_code=409, content={"detail": f"No se pudo guardar: hay un dato repetido o no válido ({exc})."})


@app.middleware("http")
async def sin_cache(request: Request, call_next):
    resp = await call_next(request)
    if not request.url.path.startswith(API):
        resp.headers["Cache-Control"] = "no-store"
    return resp


app.include_router(registro_notas.crear_router(get_db, docente_actual))  # registro de notas del curso (ponderado + Excel)
try:                                       # botón flotante «Asistente» (chatbot.py); la app funciona sin él
    import chatbot
    app.include_router(chatbot.router)
except Exception as e:
    print(f"→ Aviso: no se pudo cargar el asistente (chatbot.py): {e}")
app.mount("/", StaticFiles(directory=RAIZ / "static", html=True), name="web")


if __name__ == "__main__":
    import webbrowser

    import uvicorn

    puerto = int(os.getenv("PUERTO", "8002"))
    print(f"→ Rúbricas con IA en http://localhost:{puerto}   (Ctrl+C para detener)")
    threading.Timer(2.5, lambda: webbrowser.open(f"http://localhost:{puerto}")).start()
    uvicorn.run("app.main:app", host="127.0.0.1", port=puerto, reload=True, app_dir=str(RAIZ),
                reload_dirs=[str(RAIZ / "app"), str(RAIZ / "static")])
