# Base de datos: SQLite en memoria cargada del Excel, que se reescribe al cambiar (textos grandes aparte)
import atexit
import hashlib
import json
import os
import re
import shutil
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

LIMA = timezone(timedelta(hours=-5))
LIMITE_CELDA = 1000                 # textos más largos que esto van a un .txt aparte
MARCA = "→ archivo: "               # así empieza una celda que apunta a un archivo
RESPALDOS = 10                      # copias del Excel que se guardan en base_de_datos/respaldos
RAIZ = Path(__file__).resolve().parents[1]
CARPETA = RAIZ / "base_de_datos"    # Excel, textos, archivos, respaldos y la estructura (schema*.sql)


# Carpeta de los datos; la primera vez mueve la carpeta vieja datos/ a base_de_datos/
def _carpeta_datos() -> Path:
    if os.getenv("DATOS_DIR"):
        return Path(os.getenv("DATOS_DIR"))
    vieja = RAIZ / "datos"
    if vieja.is_dir():
        try:
            temp = vieja.rename(RAIZ / "datos_mudando")      # falla si algo de adentro está abierto (Excel)
        except OSError as e:
            print(f"→ Aviso: no se pudo mover datos/ a base_de_datos/ ({e}). Cierra el Excel y reinicia la app.")
            return vieja
        CARPETA.mkdir(exist_ok=True)
        for x in temp.iterdir():
            if not (CARPETA / x.name).exists():
                x.rename(CARPETA / x.name)
        if any(temp.iterdir()):
            print(f"→ Aviso: quedaron archivos sin mover en {temp.name}/ (ya existían en base_de_datos/).")
        else:
            temp.rmdir()
        print("→ La carpeta datos/ ahora es base_de_datos/")
    return CARPETA


DATOS = _carpeta_datos()
_ILEGAL = re.compile(r"[\000-\010]|[\013-\014]|[\016-\037]")      # caracteres que Excel no acepta en una celda


# Error al leer o guardar la base de datos en Excel
class ErrorBD(Exception):
    pass


# Valor que se guarda como JSON (igual que psycopg.types.json.Jsonb)
class Jsonb:
    def __init__(self, obj):
        self.obj = obj


def ahora() -> str:
    return datetime.now(LIMA).isoformat(timespec="seconds")


def _json(x) -> str:
    return json.dumps(x, ensure_ascii=False, default=str)


sqlite3.register_adapter(Jsonb, lambda j: _json(j.obj))
sqlite3.register_adapter(dict, _json)
sqlite3.register_adapter(list, _json)
sqlite3.register_adapter(Decimal, float)
sqlite3.register_adapter(datetime, lambda d: (d if d.tzinfo else d.replace(tzinfo=LIMA)).isoformat(timespec="seconds"))
sqlite3.register_adapter(date, lambda d: d.isoformat())


# ---- SQL estilo PostgreSQL → SQLite
_PIEZAS = re.compile(r"(=\s*ANY\s*\(\s*%s\s*\)|%s)", re.I)
_ES_ANY = re.compile(r"=\s*ANY\s*\(\s*%s\s*\)", re.I)
_DELETE_USING = re.compile(r"^\s*DELETE\s+FROM\s+(\w+)\s+(\w+)\s+USING\s+(.+?)\s+WHERE\s+(.+)$", re.I | re.S)
_DELETE_ALIAS = re.compile(r"^(\s*DELETE\s+FROM\s+\w+)\s+(?!WHERE\b|AS\b)(\w+)(\s+WHERE\b)", re.I)
_UPDATE_ALIAS = re.compile(r"^(\s*UPDATE\s+\w+)\s+(?!SET\b|AS\b)(\w+)(\s+SET\b)", re.I)
_ESCRIBE = re.compile(r"^\s*(INSERT|UPDATE|DELETE|REPLACE)\b", re.I)


# %s → ?, «= ANY(%s)» → «IN (?,?,…)», DELETE … USING → subconsulta, alias en UPDATE/DELETE → AS
def traducir(sql: str, params=None) -> tuple[str, list]:
    params = list(params or [])
    salida, valores, i = [], [], 0
    for pieza in _PIEZAS.split(sql):
        if _ES_ANY.fullmatch(pieza):
            lista = list(params[i])
            i += 1
            salida.append("IN (" + ",".join("?" * len(lista)) + ")")
            valores.extend(lista)
        elif pieza == "%s":
            salida.append("?")
            valores.append(params[i])
            i += 1
        else:
            salida.append(pieza.replace("%%", "%"))
    sql = "".join(salida)
    m = _DELETE_USING.match(sql)
    if m:
        tabla, alias, otras, cond = m.groups()
        sql = f"DELETE FROM {tabla} WHERE id IN (SELECT {alias}.id FROM {tabla} {alias}, {otras} WHERE {cond})"
    sql = _DELETE_ALIAS.sub(r"\1 AS \2\3", sql)
    sql = _UPDATE_ALIAS.sub(r"\1 AS \2\3", sql)
    return sql, valores


# ---- Resultados (filas como diccionarios)
class Resultado:
    def __init__(self, filas: list[dict], rowcount: int):
        self.filas, self.rowcount = filas, rowcount

    def fetchone(self):
        return self.filas[0] if self.filas else None

    def fetchall(self):
        return self.filas

    def __iter__(self):
        return iter(self.filas)


# Para el código que usa «with c.cursor() as cur: cur.executemany(...)»
class _Cursor:
    def __init__(self, c):
        self.c = c

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, sql, params=None):
        return self.c.execute(sql, params)

    def executemany(self, sql, seq):
        return self.c.executemany(sql, seq)


# Conexión al estilo psycopg (filas como diccionarios); autocommit, y c.transaccion() agrupa sentencias
class Conexion:
    def __init__(self, base: "BaseExcel"):
        self.base = base

    def execute(self, sql: str, params=None) -> Resultado:
        sql2, valores = traducir(sql, params)
        b = self.base
        with b.lock:
            cur = b.db.execute(sql2, valores)
            cols = [d[0] for d in cur.description] if cur.description else []
            filas = cur.fetchall() if cols else []
            n = cur.rowcount
            if _ESCRIBE.match(sql2):
                b.cambio()
        return Resultado([b.fila(cols, f) for f in filas], n)

    def executemany(self, sql: str, seq) -> int:
        n = 0
        with self.transaccion():
            for p in seq:
                n += max(self.execute(sql, p).rowcount, 0)
        return n

    def cursor(self) -> _Cursor:
        return _Cursor(self)

    # Todo lo de adentro se guarda junto o nada si hay error (no usar await adentro)
    @contextmanager
    def transaccion(self):
        b = self.base
        with b.lock:
            if b.db.in_transaction:
                yield self
                return
            b.db.execute("BEGIN")
            try:
                yield self
            except BaseException:
                b.db.execute("ROLLBACK")
                raise
            b.db.execute("COMMIT")

    def commit(self):            # compatibilidad: cada sentencia ya se guarda sola
        self.base.guardar_si_hace_falta()

    def rollback(self):
        pass


# ---- La base: SQLite en memoria ↔ Excel
_BASES: list["BaseExcel"] = []
_TIPOS_ESPECIALES = {"BOOL", "JSON", "LISTA", "FECHA", "BLOB"}


class BaseExcel:
    # solo_lectura=True: no hace respaldo ni vuelve a escribir el Excel
    def __init__(self, nombre: str, esquema: Path, solo_lectura: bool = False):
        self.nombre, self.esquema, self.solo_lectura = nombre, esquema, solo_lectura
        self.xlsx = DATOS / f"{nombre}.xlsx"
        self.dir_textos = DATOS / "textos" / nombre
        self.dir_archivos = DATOS / "archivos" / nombre
        self.lock = threading.RLock()
        self.lock_guardar = threading.Lock()
        self.sucio, self.ultimo_cambio, self.aviso_bloqueo = False, 0.0, 0.0
        self.hash_archivos: dict[str, str] = {}
        self.db = sqlite3.connect(":memory:", check_same_thread=False, isolation_level=None)
        self.db.create_function("now", 0, ahora)
        self.db.executescript(esquema.read_text(encoding="utf-8"))
        self.tablas = [r[0] for r in self.db.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY rowid")]
        self.columnas: dict[str, list[tuple[str, str]]] = {
            t: [(r[1], (r[2] or "").split("(")[0].upper()) for r in self.db.execute(f'PRAGMA table_info("{t}")')]
            for t in self.tablas}
        tipos: dict[str, set] = {}
        for cols in self.columnas.values():
            for nom, tipo in cols:
                tipos.setdefault(nom, set()).add(tipo)
        self.tipo_columna = {n: next(iter(t)) for n, t in tipos.items() if len(t) == 1 and next(iter(t)) in _TIPOS_ESPECIALES}
        self.cargar()
        self.db.execute("PRAGMA foreign_keys = ON")
        if not solo_lectura:
            _BASES.append(self)

    # ---- Filas
    def fila(self, cols: list[str], valores) -> dict:
        d = {}
        for c, v in zip(cols, valores):
            tipo = self.tipo_columna.get(c)
            if v is not None and tipo:
                try:
                    if tipo == "BOOL" and isinstance(v, (int, float)):
                        v = bool(v)
                    elif tipo in ("JSON", "LISTA") and isinstance(v, str):
                        v = json.loads(v)
                    elif tipo == "FECHA" and isinstance(v, str):
                        f = datetime.fromisoformat(v.replace("Z", "+00:00"))
                        v = f if f.tzinfo else f.replace(tzinfo=LIMA)
                except ValueError:
                    pass
            d[c] = v
        return d

    def conexion(self) -> Conexion:
        return Conexion(self)

    def cambio(self):
        self.sucio, self.ultimo_cambio = True, time.time()

    # ---- Cargar el Excel
    def _respaldar(self):
        try:
            carpeta = DATOS / "respaldos"
            carpeta.mkdir(parents=True, exist_ok=True)
            shutil.copy2(self.xlsx, carpeta / f"{self.nombre}_{datetime.now():%Y%m%d-%H%M%S}.xlsx")
            viejos = sorted(carpeta.glob(f"{self.nombre}_*.xlsx"))
            for f in viejos[:-RESPALDOS]:
                f.unlink(missing_ok=True)
        except OSError as e:
            print(f"→ Aviso: no se pudo hacer el respaldo de {self.xlsx.name}: {e}")

    def _leer_celda(self, v, tipo: str):
        if isinstance(v, str) and v.startswith(MARCA):
            ruta = DATOS / v[len(MARCA):].strip()
            try:
                datos = ruta.read_bytes()
            except OSError:
                print(f"→ Aviso: falta el archivo {ruta} (se deja vacío)")
                return None
            self.hash_archivos[str(ruta)] = hashlib.sha1(datos).hexdigest()
            return datos if tipo == "BLOB" else datos.decode("utf-8")
        if v is None or v == "":
            return None
        if isinstance(v, bool):
            return int(v)
        if isinstance(v, datetime):
            return (v if v.tzinfo else v.replace(tzinfo=LIMA)).isoformat(timespec="seconds")
        if tipo == "BOOL" and isinstance(v, str):
            return 1 if v.strip().upper() in ("TRUE", "VERDADERO", "SI", "SÍ", "1", "X") else 0
        return v

    def cargar(self):
        if not self.xlsx.exists():
            if not self.solo_lectura:
                print(f"→ Base de datos «{self.nombre}» nueva: se guardará en {self.xlsx.relative_to(RAIZ) if self.xlsx.is_relative_to(RAIZ) else self.xlsx}")
            return
        from openpyxl import load_workbook
        if not self.solo_lectura:
            self._respaldar()
        try:
            wb = load_workbook(self.xlsx, read_only=True, data_only=True)
        except Exception as e:
            raise ErrorBD(f"No se pudo abrir {self.xlsx}: {e}. Hay copias en base_de_datos/respaldos.") from e
        total = 0
        with self.lock:
            self.db.execute("PRAGMA foreign_keys = OFF")
            self.db.execute("BEGIN")
            for t in self.tablas:
                if t not in wb.sheetnames:
                    continue
                filas = wb[t].iter_rows(values_only=True)
                cab = next(filas, None)
                if not cab:
                    continue
                tipos = dict(self.columnas[t])
                usar = [(i, str(c)) for i, c in enumerate(cab) if c is not None and str(c) in tipos]
                if not usar:
                    continue
                sql = f'INSERT INTO "{t}" ({", ".join(f"{chr(34)}{c}{chr(34)}" for _, c in usar)}) VALUES ({", ".join("?" * len(usar))})'
                for f in filas:
                    if not f or all(v is None for v in f):
                        continue
                    valores = [self._leer_celda(f[i] if i < len(f) else None, tipos[c]) for i, c in usar]
                    try:
                        self.db.execute(sql, valores)
                        total += 1
                    except sqlite3.Error as e:
                        print(f"→ Aviso: fila de «{t}» no cargada ({e}): {valores[:4]}…")
            self.db.execute("COMMIT")
            malas = self.db.execute("PRAGMA foreign_key_check").fetchall()
            if malas:
                print(f"→ Aviso: {len(malas)} fila(s) de {self.xlsx.name} apuntan a registros que no existen")
        wb.close()
        if not self.solo_lectura:
            print(f"→ Base de datos «{self.nombre}»: {total} registro(s) cargados de {self.xlsx.name}")

    # ---- Guardar el Excel
    def _a_archivo(self, rel: Path, datos: bytes, usados: set) -> str:
        ruta = DATOS / rel
        usados.add(str(ruta))
        h = hashlib.sha1(datos).hexdigest()
        if self.hash_archivos.get(str(ruta)) != h or not ruta.exists():
            ruta.parent.mkdir(parents=True, exist_ok=True)
            tmp = ruta.with_name(ruta.name + ".tmp")
            tmp.write_bytes(datos)
            os.replace(tmp, ruta)
            self.hash_archivos[str(ruta)] = h
        return MARCA + rel.as_posix()

    def _celda(self, t: str, fila: dict, col: str, tipo: str, v, usados: set):
        if v is None:
            return None
        if tipo == "BLOB" or isinstance(v, (bytes, memoryview)):
            ext = re.sub(r"[^\w]", "", str(fila.get("extension") or "")) or "bin"
            return self._a_archivo(Path("archivos") / self.nombre / t / f"{fila.get('id')}.{col}.{ext}", bytes(v), usados)
        if tipo == "BOOL":
            return bool(v)
        if isinstance(v, str) and (len(v) > LIMITE_CELDA or _ILEGAL.search(v) or v.startswith((MARCA, "="))):
            return self._a_archivo(Path("textos") / self.nombre / t / f"{fila.get('id')}.{col}.txt", v.encode("utf-8"), usados)
        return v

    # Escribe el Excel completo (y los .txt que cambiaron); devuelve False si el archivo está bloqueado
    def guardar(self) -> bool:
        if self.solo_lectura:
            return False
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter
        with self.lock_guardar:
            with self.lock:                                  # foto de los datos (rápido); el Excel se arma afuera
                self.sucio = False
                foto = {}
                for t in self.tablas:
                    cur = self.db.execute(f'SELECT * FROM "{t}" ORDER BY id')
                    cols = [d[0] for d in cur.description]
                    foto[t] = (cols, cur.fetchall())
            usados: set = set()
            wb = Workbook()
            info = wb.active
            info.title = "Info"
            cab_fill, cab_font = PatternFill("solid", fgColor="00843D"), Font(bold=True, color="FFFFFF")
            info.append([f"Base de datos «{self.nombre}» — RubriBetter"])
            info["A1"].font = Font(bold=True, size=14)
            info.append([f"Guardado: {datetime.now():%d/%m/%Y %H:%M:%S}"])
            info.append(["No edites este archivo mientras la app está abierta: la app lo vuelve a escribir."])
            info.append([f"Los textos de más de {LIMITE_CELDA} caracteres están en base_de_datos/{(Path('textos') / self.nombre).as_posix()} "
                         "(la celda dice «→ archivo: …»)."])
            info.append([])
            info.append(["Tabla", "Registros", "Columnas"])
            for c in info[6]:
                c.fill, c.font = cab_fill, cab_font
            for t in self.tablas:
                info.append([t, len(foto[t][1]), ", ".join(foto[t][0])])
            info.column_dimensions["A"].width, info.column_dimensions["B"].width, info.column_dimensions["C"].width = 28, 12, 120
            for t in self.tablas:
                cols, filas = foto[t]
                tipos = dict(self.columnas[t])
                ws = wb.create_sheet(t[:31])
                ws.append(cols)
                anchos = [len(c) + 2 for c in cols]
                for f in filas:
                    d = dict(zip(cols, f))
                    fila = [self._celda(t, d, c, tipos.get(c, ""), v, usados) for c, v in zip(cols, f)]
                    ws.append(fila)
                    for i, v in enumerate(fila):
                        if v is not None:
                            anchos[i] = max(anchos[i], min(len(str(v)), 60))
                for i, c in enumerate(ws[1], 1):
                    c.fill, c.font, c.alignment = cab_fill, cab_font, Alignment(vertical="center")
                    ws.column_dimensions[get_column_letter(i)].width = min(anchos[i - 1] + 2, 62)
                ws.freeze_panes = "A2"
                if filas:
                    ws.auto_filter.ref = ws.dimensions
            self.xlsx.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.xlsx.with_name(f"~{self.xlsx.stem}.guardando.xlsx")
            try:
                wb.save(tmp)
                os.replace(tmp, self.xlsx)
            except PermissionError:
                tmp.unlink(missing_ok=True)
                self.sucio = True
                if time.time() - self.aviso_bloqueo > 60:
                    self.aviso_bloqueo = time.time()
                    print(f"→ Aviso: no se pudo guardar {self.xlsx.name}: ¿está abierto en Excel? Ciérralo; "
                          "la app reintenta sola y los datos siguen en memoria.")
                return False
            for carpeta in (self.dir_textos, self.dir_archivos):     # textos/archivos de registros que ya no existen
                if carpeta.exists():
                    for f in carpeta.rglob("*"):
                        if f.is_file() and str(f) not in usados and not f.name.endswith(".tmp"):
                            f.unlink(missing_ok=True)
                            self.hash_archivos.pop(str(f), None)
                    for d in sorted((d for d in carpeta.rglob("*") if d.is_dir()), key=lambda d: -len(d.parts)):
                        try:
                            d.rmdir()                                 # carpetas que quedaron vacías
                        except OSError:
                            pass
            return True

    def guardar_si_hace_falta(self):
        if self.sucio:
            try:
                self.guardar()
            except Exception as e:
                self.sucio = True
                print(f"→ Aviso: no se pudo guardar {self.xlsx.name}: {e}")


# Una «conexión» por petición: al terminar se guarda el Excel si algo cambió
@contextmanager
def conexion_de(base: BaseExcel):
    c = base.conexion()
    try:
        yield c
    finally:
        base.guardar_si_hace_falta()


# ---- Guardado en segundo plano y al cerrar
def _guardian():
    while True:
        time.sleep(0.7)
        for b in list(_BASES):
            if b.sucio and time.time() - b.ultimo_cambio > 0.5:
                b.guardar_si_hace_falta()


threading.Thread(target=_guardian, daemon=True, name="guardar-excel").start()
atexit.register(lambda: [b.guardar_si_hace_falta() for b in _BASES])
