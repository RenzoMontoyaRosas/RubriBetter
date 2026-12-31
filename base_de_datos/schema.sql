-- Rúbricas con IA: 13 tablas (dialecto SQLite) que bd.py crea en memoria y persiste en base_de_datos/rubricas_ia.xlsx
-- Tipos propios: BOOL, FECHA (ISO hora de Lima), JSON, LISTA (JSON); textos grandes van a base_de_datos/textos/

CREATE TABLE IF NOT EXISTS docente (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    nombres     TEXT NOT NULL,
    correo      TEXT NOT NULL UNIQUE,
    clave_hash  TEXT NOT NULL,
    creado      FECHA NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S-05:00', 'now', '-5 hours'))
);

CREATE TABLE IF NOT EXISTS curso (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    docente_id       INTEGER NOT NULL REFERENCES docente(id) ON DELETE CASCADE,
    nombre           TEXT NOT NULL,
    codigo           TEXT,
    periodo          TEXT,
    creado           FECHA NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S-05:00', 'now', '-5 hours')),
    nota_minima      REAL NOT NULL DEFAULT 10.5,      -- nota aprobatoria
    vacias_cero      BOOL NOT NULL DEFAULT 0,         -- notas vacías = 0 al cerrar
    redondear        BOOL NOT NULL DEFAULT 1,         -- nota final entera
    plantilla_nombre TEXT,                            -- formato de Excel del docente
    plantilla_ruta   TEXT,
    plantilla        JSON                             -- qué es cada columna del formato
);

-- Tarea evaluable con su guía PDF (su texto es el contexto para la IA)
CREATE TABLE IF NOT EXISTS tarea (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    curso_id     INTEGER NOT NULL REFERENCES curso(id) ON DELETE CASCADE,
    titulo       TEXT NOT NULL,
    guia_nombre  TEXT,
    guia_ruta    TEXT,
    guia_texto   TEXT,
    guia_paginas INTEGER,
    creado       FECHA NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S-05:00', 'now', '-5 hours')),
    exigencia    TEXT NOT NULL DEFAULT 'BAJO'         -- ALTO / BAJO (MUY_ALTO y MODERADO antiguos se leen como ALTO y BAJO)
);

-- Una rúbrica por tarea: BORRADOR (editable) → PUBLICADA (para calificar)
CREATE TABLE IF NOT EXISTS rubrica (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    tarea_id        INTEGER NOT NULL UNIQUE REFERENCES tarea(id) ON DELETE CASCADE,
    estado          TEXT NOT NULL DEFAULT 'BORRADOR' CHECK (estado IN ('BORRADOR', 'PUBLICADA')),
    origen          TEXT NOT NULL DEFAULT 'IA' CHECK (origen IN ('IA', 'MANUAL')),
    puntaje_max     REAL NOT NULL DEFAULT 20,
    instrucciones   TEXT,                             -- lo que el docente le pidió a la IA
    modelo          TEXT,                             -- modelo que la generó o demo-local
    actualizado     FECHA NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S-05:00', 'now', '-5 hours')),
    modo            TEXT NOT NULL DEFAULT 'TEXTO',    -- TEXTO o IMAGENES
    imagenes_vistas TEXT                              -- lo que la IA dijo ver en las imágenes
);

CREATE TABLE IF NOT EXISTS criterio (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    rubrica_id  INTEGER NOT NULL REFERENCES rubrica(id) ON DELETE CASCADE,
    orden       INTEGER NOT NULL,
    nombre      TEXT NOT NULL,
    descripcion TEXT,
    peso        REAL NOT NULL CHECK (peso > 0 AND peso <= 100)        -- los pesos suman 100
);

CREATE TABLE IF NOT EXISTS nivel (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    criterio_id INTEGER NOT NULL REFERENCES criterio(id) ON DELETE CASCADE,
    orden       INTEGER NOT NULL,
    nombre      TEXT NOT NULL,
    proporcion  REAL NOT NULL CHECK (proporcion BETWEEN 0 AND 1),     -- 1 = puntaje completo del criterio
    descriptor  TEXT NOT NULL DEFAULT ''
);

-- ---- Registro de notas del curso
CREATE TABLE IF NOT EXISTS componente (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    curso_id INTEGER NOT NULL REFERENCES curso(id) ON DELETE CASCADE,
    orden    INTEGER NOT NULL,
    nombre   TEXT NOT NULL,
    peso     REAL NOT NULL CHECK (peso >= 0 AND peso <= 100)           -- % del promedio final
);

CREATE TABLE IF NOT EXISTS evaluacion (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    componente_id INTEGER NOT NULL REFERENCES componente(id) ON DELETE CASCADE,
    orden         INTEGER NOT NULL,
    nombre        TEXT NOT NULL,
    peso          REAL NOT NULL DEFAULT 1 CHECK (peso > 0),            -- peso relativo dentro del componente
    tarea_id      INTEGER UNIQUE REFERENCES tarea(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS alumno (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    curso_id INTEGER NOT NULL REFERENCES curso(id) ON DELETE CASCADE,
    codigo   TEXT,
    nombres  TEXT NOT NULL,
    demo     BOOL NOT NULL DEFAULT 0                                   -- datos de demostración
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_alumno_codigo ON alumno (curso_id, codigo) WHERE codigo IS NOT NULL;

CREATE TABLE IF NOT EXISTS nota (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    evaluacion_id INTEGER NOT NULL REFERENCES evaluacion(id) ON DELETE CASCADE,
    alumno_id     INTEGER NOT NULL REFERENCES alumno(id) ON DELETE CASCADE,
    valor         REAL NOT NULL CHECK (valor >= 0 AND valor <= 20),
    demo          BOOL NOT NULL DEFAULT 0,
    UNIQUE (evaluacion_id, alumno_id)
);

-- ---- Trabajos y calificaciones
-- Trabajo de un estudiante (no es usuario: solo nombre y código)
CREATE TABLE IF NOT EXISTS entrega (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    tarea_id        INTEGER NOT NULL REFERENCES tarea(id) ON DELETE CASCADE,
    estudiante      TEXT NOT NULL,
    codigo          TEXT,
    archivo_nombre  TEXT NOT NULL,
    archivo_ruta    TEXT NOT NULL,
    texto           TEXT,
    subido          FECHA NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S-05:00', 'now', '-5 hours')),
    alumno_id       INTEGER REFERENCES alumno(id) ON DELETE SET NULL,   -- alumno del curso asociado
    deteccion       JSON                -- autoría: % de IA de los detectores, estilo y metadatos del archivo
);

CREATE TABLE IF NOT EXISTS calificacion (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    entrega_id  INTEGER NOT NULL UNIQUE REFERENCES entrega(id) ON DELETE CASCADE,
    rubrica_id  INTEGER NOT NULL REFERENCES rubrica(id) ON DELETE CASCADE,
    nota        REAL,
    estado      TEXT NOT NULL DEFAULT 'BORRADOR' CHECK (estado IN ('BORRADOR', 'CONFIRMADA')),
    comentario  TEXT,
    modelo      TEXT,                     -- quién propuso la nota (vacío = docente)
    actualizado FECHA NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S-05:00', 'now', '-5 hours')),
    modo        TEXT,                     -- TEXTO / IMAGENES (vacío = docente)
    exigencia   TEXT                      -- nivel de exigencia con que calificó la IA
);

CREATE TABLE IF NOT EXISTS calificacion_detalle (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    calificacion_id INTEGER NOT NULL REFERENCES calificacion(id) ON DELETE CASCADE,
    criterio_id     INTEGER NOT NULL REFERENCES criterio(id) ON DELETE CASCADE,
    nivel_id        INTEGER NOT NULL REFERENCES nivel(id) ON DELETE CASCADE,
    justificacion   TEXT,
    fuente          TEXT NOT NULL DEFAULT 'IA' CHECK (fuente IN ('IA', 'DOCENTE')),
    UNIQUE (calificacion_id, criterio_id)
);

CREATE INDEX IF NOT EXISTS ix_curso_docente ON curso (docente_id);
CREATE INDEX IF NOT EXISTS ix_tarea_curso ON tarea (curso_id);
CREATE INDEX IF NOT EXISTS ix_entrega_tarea ON entrega (tarea_id);
CREATE INDEX IF NOT EXISTS ix_entrega_alumno ON entrega (alumno_id);
CREATE INDEX IF NOT EXISTS ix_componente_curso ON componente (curso_id);
CREATE INDEX IF NOT EXISTS ix_evaluacion_comp ON evaluacion (componente_id);
CREATE INDEX IF NOT EXISTS ix_alumno_curso ON alumno (curso_id);
