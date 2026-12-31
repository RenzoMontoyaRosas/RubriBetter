# Chatbox_context — Rúbricas con IA (RubriBetter, versión nueva)

> Fuente ÚNICA de conocimiento del asistente (`chatbot.py`). Reúne y reemplaza `README.md` (versión larga),
> `Contexto/contexto_y_avances.txt` y `Contexto/guion_pitch.txt`. Si algo cambia en el proyecto, se actualiza AQUÍ.
> Al asistente: responde en español, informal y conciso; da soluciones completas e indica qué archivos se modifican
> o crean. Lo que no esté en este documento no está confirmado: dilo y marca tus ideas como sugerencia.

---

## 1. Resumen

- **Qué es:** sistema web para **docentes** que automatiza la evaluación con IA. Lema: **"La IA propone; el docente decide."**
- **Nombre:** Rúbricas con IA / RubriBetter (versión simplificada).
- **Proyecto universitario:** UCSM (Arequipa), Escuela Profesional de Ingeniería de Sistemas (EPIS), curso
  **Innovación y Emprendedurismo (E)-04**, periodo **2026-II**.
- **Equipo:** "Los Proyectados" (3 integrantes).
- **Problema:** calificar bien toma mucho tiempo: armar una rúbrica clara, leer cada trabajo completo (informes de decenas
  o cientos de páginas, con imágenes y tablas) y pasar las notas a un registro con pesos. Con muchos alumnos y secciones la
  retroalimentación llega tarde, el criterio cambia de un trabajo a otro y se pierden horas transcribiendo notas a Excel.
- **Flujo principal (7 pasos):**
  1. El docente sube la **guía de la actividad en PDF**.
  2. La **IA lee la guía completa y genera la rúbrica**: criterios, pesos y 4 niveles con descriptores.
  3. El docente la **edita** en una cuadrícula (puede pedir que la IA rehaga un solo criterio) y la **publica**.
  4. Sube los **trabajos de los estudiantes** (PDF o Word, varios a la vez).
  5. La **IA califica** cada trabajo: elige un nivel por criterio, lo justifica con evidencia y calcula la nota.
  6. El docente revisa, ajusta con un clic y **confirma la nota**.
  7. Las notas pasan al **registro de notas del curso** y se descargan en **Excel con fórmulas**.
- **Módulos extra:** registro de notas del curso con promedio ponderado y el **asistente** (este chatbot).
- **Estado:** el MVP funciona de punta a punta. Siguiente paso: piloto con trabajos reales.

## 2. Guía de uso (qué hace el docente en la interfaz)

1. **Entrar:** `http://localhost:8002` → «Ingresar» o «Crear cuenta». Cuenta de prueba: `docente@ucsm.edu.pe` / `docente123`.
2. **Curso:** barra lateral «Mis cursos» (con buscador si hay más de 3) → «Nuevo curso» (nombre, código, periodo). En la cabecera del
   curso: «Registro de notas», «Descargar notas», «+ Nueva tarea» (también la tarjeta punteada «Nueva tarea») y «Eliminar curso»
   (botón rojo discreto; borra también sus tareas y archivos).
3. **Tarea:** en el curso, «+ Nueva tarea» (título + guía PDF opcional). Cada tarea tiene 3 pasos numerados (1 → 2 → 3):
   - **1 · Guía y rúbrica** (`#/tarea/ID/rubrica`): ver la guía, «Generar con IA» (un solo botón),
     editar la cuadrícula («+ Agregar criterio», pesos, descriptores, «Regenerar con IA» por criterio), «Guardar borrador»,
     «Publicar rúbrica», «Editar (despublicar)» y **descargar la rúbrica en Word**. También se puede crear manualmente.
   - **2 · Calificar trabajos** (`#/tarea/ID/notas`): subir trabajos (varios a la vez) y «Calificar con IA» trabajo por
     trabajo (no hay calificación en lote; el **nivel de exigencia** se elige en la revisión). Abrir un trabajo lleva a la
     **revisión** (`#/tarea/ID/notas/EID`): documento a la izquierda, cuadrícula clicable a la derecha con la justificación
     de la IA bajo cada criterio, comentario, «Guardar», «Confirmar nota», «Reabrir para editar», Anterior / Siguiente.
   - **3 · Descargar notas** (`#/tarea/ID/descargar`): listado del curso (tarjetas que filtran, buscador, ordenar por nota) y
     un solo botón: «Descargar Excel» (estándar con fórmulas).
4. **Registro de notas del curso** (`#/curso/ID/registro`; ya no hay botón en la cabecera del curso): componentes y pesos,
   alumnos, notas, Excel con fórmulas (ver §5).
5. **Asistente:** botón flotante **«Asistente»** abajo a la derecha en todas las pantallas (ver §7).
6. **Barra superior:** botón para ocultar/mostrar el menú lateral, saludo y fecha, botón **sol/luna**
   (modo claro/oscuro) y el **avatar** con las iniciales (menú: cambiar modo, Cerrar sesión).

## 3. Reglas del negocio

- **Solo existe el rol docente.** Los estudiantes no son usuarios: son un nombre (y código opcional) en cada entrega.
- **Una rúbrica por tarea.** Estados `BORRADOR` / `PUBLICADA`; origen `IA` / `MANUAL`; puntaje máximo 20.
- **Pesos** de criterios solo en **múltiplos de 5** (5, 10, 15…), mínimo 5, y siempre **suman 100**.
- **4 niveles fijos** en todos los criterios: **Excelente 100 %**, **Satisfactorio 75 %**, **En proceso 50 %**, **Insuficiente 0 %**.
- **Nota sobre 20:** `nota = Σ (peso % / 100 × 20 × proporción del nivel elegido)`.
  Ej.: criterio de peso 30 en Satisfactorio aporta 0,30 × 20 × 0,75 = 4,5 puntos.
- Rúbrica **publicada = no editable**. Se puede despublicar solo si aún no hay trabajos calificados con ella.
- Calificar requiere rúbrica **publicada**. Nota **confirmada = no editable** («Reabrir para editar» la vuelve a BORRADOR).
- La nota la recalcula el backend (`recalcular_nota`) cada vez que cambia un nivel. Clic sobre el nivel ya elegido lo deselecciona.
- Solo las calificaciones **confirmadas** cuentan en el registro de notas.
- Interfaz **sin emojis**, con los **colores de la UCSM (verde)** y **modo claro / oscuro** (ver §8.7).

## 4. Inteligencia artificial

### 4.1 Configuración
- API **compatible con OpenAI** (`/chat/completions`): sirve cualquier proveedor (apinex, DeepSeek…). Se configura en `.env`
  con `IA_API_KEY`, `IA_BASE_URL`, `IA_MODEL`.
- **Proveedor actual:** apinex (`https://api.apinex.bond/v1`), modelo **`free/gpt-6-luna`**, plan gratuito con límite de
  **10M tokens por día** (se reinicia 00:00 UTC). Antes se planeaba DeepSeek V4.
- **Sin `IA_API_KEY` → modo "demo-local"**: sin IA real, reglas (ver §4.9). Sirve para probar sin costo.
- Pendiente: confirmar con la API real si `free/gpt-6-luna` acepta imágenes (la función ya está hecha).

### 4.2 Lectura del documento (`documento.py`) — siempre COMPLETO, sin límite de páginas
- **Texto de todas las páginas** (PyMuPDF, en orden de lectura) con las **tablas como filas** `a | b | c` en su lugar
  (PDF: `find_tables` en páginas con líneas; Word: `<w:tbl>`). Los gráficos nativos de Word van como **datos** (título, series, valores).
- **Solo las zonas visuales van como imagen** (modo normal): imágenes pegadas (capturas, fotos, escaneos) y gráficos o
  diagramas dibujados (`cluster_drawings`), recortados a su zona, JPEG de máx. `IA_MAX_PX` (1280). Si cubren más del 60 %
  de la página se envía la página completa (p. ej. escaneada). Las páginas solo de texto **no** van como imagen.
- **Se descartan:** imágenes/dibujos idénticos en 3 o más páginas (logos, fondos, marcas de agua), íconos chicos
  (< 60×40 pt; Word < 100×80 px), duplicados exactos y formatos que los modelos no leen (EMF/WMF).
- En el texto queda la marca `[Imagen n]`; cada imagen se envía como "Imagen n (pág. p)".
- Prueba: PDF de 100 páginas con logo en todas, 14 capturas, 3 gráficos, tablas y 1 página escaneada → se lee en ~2,5 s y
  queda en 18 imágenes (100 logos omitidos).
- **Sin OCR:** los PDF escaneados no tienen texto; solo se leen como imagen de página completa en modo normal.
- El texto que se guarda al subir (`entrega.texto`, `tarea.guia_texto`, con pypdf) solo se usa para mostrarlo, para el
  aviso "sin texto" y como respaldo; la IA siempre lee el archivo completo.

### 4.3 Documentos largos: partes, lotes, paralelo y caché (`ia.py → _contexto`)
- **Si cabe** (texto ≤ `IA_MAX_TEXTO_DIRECTO` = 80 000 caracteres e imágenes ≤ `IA_IMAGENES_POR_LOTE` = 8): un solo pedido.
- **Si no cabe:** texto en partes de `IA_TROZO_TEXTO` (40 000 car. ≈ 10 000 tokens, sin cortar páginas) e imágenes en lotes.
  Cada parte devuelve lo útil (guía: requisitos; trabajo: evidencia por criterio) y cada lote la descripción de sus imágenes.
  Corren **en paralelo** (`IA_PARALELO` = 3; bajar a 1 si el proveedor da 429) y un **pedido final** junta todo.
- **Caché** en `uploads/cache/` (clave = modelo + contenido + rúbrica): regenerar un criterio o la rúbrica, o recalificar
  el mismo trabajo, **no vuelve a pagar** las partes ya analizadas.
- La interfaz muestra lo analizado, p. ej. "Analizado: 100 pág., 18 imagen(es) en 3 lote(s), 100 repetida(s) omitida(s),
  texto en 7 partes, 11 llamada(s) a la IA".
- **Consumo aprox.:** informe de 100 páginas ≈ 70 000 tokens en optimizado; con 60 imágenes ≈ 110 000 tokens.

### 4.4 Generar la rúbrica (un solo botón)
- **Generar con IA**: envía la guía completa (texto + tablas + zonas con imágenes/gráficos). Tooltip "Texto, imágenes y tablas".
- Ya no hay botón «optimizado» (solo texto) en la interfaz; la API aún acepta `modo: "texto"`.
- Parámetros: `{instrucciones, n_criterios, modo: "imagenes"}`; se guarda como BORRADOR.
- La IA devuelve `imagenes_vistas` (se guarda en la BD) pero la interfaz ya NO lo muestra, ni el chip del modelo en la rúbrica.
  Si el modelo no acepta imágenes, el error pide poner en `IA_MODEL` un modelo con visión.
- `normalizar_rubrica` fuerza los 4 niveles estándar y reparte los pesos en múltiplos de 5 (`pesos_de_5`, método del mayor resto).

### 4.5 Regenerar un criterio (ahorro de tokens)
- En la cuadrícula en edición, cada criterio tiene **«Regenerar con IA»** con una indicación opcional.
- Rehace solo ese criterio: conserva su peso y recibe los nombres de los otros para no repetirlos.
- Usa el **mismo modo** de la rúbrica (`rubrica.modo`) y la guía completa (partes en caché → 1 sola llamada).
- No se guarda solo: queda como "cambios sin guardar" hasta «Guardar borrador».

### 4.6 Calificar trabajos (un solo botón)
- **Calificar con IA**: envía el trabajo completo (texto + tablas + zonas con imágenes/gráficos); ya no hay «optimizado».
- Está en la fila de cada trabajo y en la revisión (el docente califica trabajo por trabajo; ya no hay lote).
- Se envían también la rúbrica con ids y la lista de requisitos de la guía (si la guía no tiene texto, un resumen de 6 000 caracteres).
- El modo se guarda en `calificacion.modo` y se ve en el chip del modelo ("con imágenes" / "solo texto").
- **Calibración en 2 capas** (para que la IA no regale nota; antes un trabajo muy incompleto sacó 16 en Moderado):
  1. **La IA verifica la guía punto por punto** (`SISTEMA_CALIFICAR`): cada requisito de la guía (`requisitos_guia`, se
     extrae una vez y queda en caché; se usa en los 4 niveles) queda en **CUMPLE** (completo y correcto, con la evidencia
     pedida), **PARCIAL** (incompleto, superficial, sin captura/resultado o con errores) o **FALTA** (no está, solo se
     menciona o es un título sin desarrollo), con su evidencia. Por criterio declara qué requisitos le tocan, su
     **elaboración** (BUENA / BASICA / POBRE) y sus **errores graves**, y recién elige el nivel. Lleva ejemplos de
     calibración (p. ej. "hace 4 de 10 actividades → nota ~7-10, nunca 14+"). Ante la duda, el nivel más bajo. No exige
     cosas que ni el descriptor ni la guía piden; si se cumple todo lo de Excelente con buena elaboración, es Excelente.
  2. **El servidor aplica topes** (`aplicar_exigencia` en `ia.py`): ningún criterio queda por encima de lo que permiten
     sus requisitos en FALTA/PARCIAL, su elaboración y sus errores; los criterios transversales (redacción, formato,
     referencias, sin requisitos propios) tienen además un tope por la **cobertura global** de la guía (`TOPE_GLOBAL`).
     Solo baja, nunca sube. Si baja un nivel, la justificación dice «[Ajustado de «X» a «Y» por exigencia …: motivo (req. 5, 7)]».
- Respuesta de la IA: `{"requisitos":[{"n","estado","evidencia"}], "criterios":[{"criterio_id","requisitos","elaboracion",
  "errores_graves","nivel_id","justificacion"}], "comentario_general"}`; se validan los ids y, si no verifica al menos el
  90 % de los requisitos, se le vuelve a pedir.
- Al comentario general se agrega «Requisitos de la guía: X de N cumplidos, Y a medias, Z sin hacer (cobertura %)» con la
  lista de lo que falta y lo que está a medias. En la pantalla en vivo, el paso final muestra ese resumen.
- Prueba con una IA simulada benevolente (12 requisitos: 4 cumplidos, 3 a medias, 5 sin hacer; la IA propuso 17,5):
  queda en **7,5** en Moderado/Alto/Muy alto y **9** en Bajo. Un trabajo completo y bien hecho sigue en 20.
- Documentos largos: cada parte anota también los requisitos que aparecen (`[req n]`); lo que no aparece en ninguna parte = FALTA.

### 4.7 Nivel de exigencia (selector en la revisión de cada trabajo; se guarda por tarea)
Topes por criterio (nivel máximo posible; los errores graves bajan además):
| Nivel | Excelente solo si… | Máx. Satisfactorio | Máx. En proceso | Insuficiente |
|---|---|---|---|---|
| **Muy alto** | todo CUMPLE, elaboración BUENA, sin errores, presentación impecable | 1 PARCIAL o elaboración BASICA | 1 FALTA, 2 PARCIAL, POBRE o 1 error grave | 2+ FALTA o < 50 % cumplido |
| **Alto** | todo CUMPLE, elaboración BUENA, coherente | 1 PARCIAL o elaboración BASICA | 1 FALTA, 2+ PARCIAL, POBRE o 1 error grave | 2+ FALTA o < 50 % |
| **Moderado** (por defecto) | todo CUMPLE con elaboración BUENA | 1 PARCIAL o elaboración BASICA | **1 FALTA** (no se perdona), 2+ PARCIAL o POBRE | 2+ FALTA o < 50 %; 1 error grave baja un nivel |
| **Bajo** | ningún FALTA, máx. 1 PARCIAL, elaboración BASICA o BUENA | todos presentes pero 2+ PARCIAL | 1 FALTA o POBRE (cada punto debe estar al menos mínimamente hecho y explicado) | 3+ FALTA o < 50 % |
- Tope global para criterios transversales según la cobertura de la guía (Satisf. / En proceso / Insuf.): Muy alto
  < 95 / 80 / 40 % · Alto < 90 / 70 / 35 % · Moderado < 85 / 60 / 30 % · Bajo < 75 / 50 / 20 %.
- Se guarda en `tarea.exigencia` (`MUY_ALTO`/`ALTO`/`MODERADO`/`BAJO`) y en `calificacion.exigencia`.
- En demo-local la exigencia sube o baja los umbrales de las reglas.
- Es "entrenamiento" por instrucciones + reglas: el modelo no se reentrena. Si aún es benevolente, se ajustan los textos
  de `EXIGENCIAS`, `SISTEMA_CALIFICAR` o los topes de `_tope_criterio` / `TOPE_GLOBAL` en `app/ia.py`.

### 4.8 Calificación en vivo (pantallita de progreso)
- `POST /api/entregas/{id}/calificar-ia/en-vivo`: el servidor califica en un hilo y envía **una línea JSON por evento**
  (`application/x-ndjson`); el navegador la lee con `fetch` + `getReader`.
- Eventos: `inicio` (estudiante, archivo, modo, exigencia, modelo) · `paso` {id, texto, estado `pendiente`/`en_curso`/`listo`/`error`,
  detalle, cache} · `criterios` (nivel, puntos y justificación por criterio) · `fin` (resultado) · `error`.
- Se ve: lectura del documento, requisitos de la guía, cada parte de texto y lote de imágenes **con sus páginas** y lo que
  encontró la IA, y la decisión final. Lo cacheado dice "ya analizado antes, sin costo". Barra de progreso y cronómetro.
- Al terminar: nota propuesta y «Revisar y confirmar». «Seguir en segundo plano» cierra la ventana sin detener la
  calificación.

### 4.9 Robustez y demo-local
- Pide JSON (`response_format: json_object`); si el proveedor responde 400/422 reintenta sin `response_format` ni `temperature`.
- Reintenta ante 429/5xx con espera creciente. Quita bloques `<think>` y cercas ```json; si el JSON no es válido reintenta
  una vez explicando el error.
- Calificación: hasta 3 intentos, `max_tokens` amplio (`IA_MAX_SALIDA`) y JSON cortado se repara. Lo válido de cada
  intento se junta (si un reintento solo trae los criterios que faltaban, se completa con lo anterior); el reintento le
  dice a la IA qué criterios faltan con sus `nivel_id` válidos. Si la IA usa posición (1…n) o el nombre del criterio o
  del nivel en vez del id, se interpreta igual.
- **demo-local:** rúbrica con las actividades numeradas de la guía + "Estructura y redacción" + "Referencias"; calificación
  por reglas (secciones presentes, citas `[n]`, palabras clave, extensión).

## 5. Registro de notas del curso y Excel

### 5.1 Estructura y cálculo (`registro.py`)
- **Componentes** con peso % que suman 100; plantilla típica («Usar plantilla típica»): Prácticas 20 % (tareas del curso),
  Examen 40 % (parcial y final), Cuestionarios 10 %, Participaciones 30 %. Cada componente tiene **evaluaciones** con
  **peso relativo** (× 1 por defecto; p. ej. examen final × 2).
- Una evaluación puede **venir de una tarea**: su nota es la calificación **confirmada** del alumno (las propuestas sin
  confirmar se ven tachadas y no cuentan). Si el alumno no tiene trabajo calificado se puede escribir la nota a mano (borde punteado).
- **Alumnos:** se crean solos desde los trabajos subidos (por código, si no por nombre; `entrega.alumno_id`), con «+ Alumno»
  o «Pegar lista de alumnos». Los que tienen trabajos no se pueden quitar.
- **Cuadrícula tipo Excel:** el promedio se recalcula al instante; Enter baja a la fila siguiente; se puede pegar un bloque
  de Excel (códigos, nombres, notas) y se crean las filas que falten.
- **Fórmulas (iguales en web y Excel):** promedio del componente = Σ(nota × peso relativo) / Σ(pesos que cuentan);
  ponderado = Σ(promedio × peso %) / Σ(pesos % que cuentan); nota final redondeada (opcional); condición según la nota
  mínima (**10,5** por defecto). «Notas vacías cuentan como 0»: NO = avance (solo lo evaluado) · SÍ = cierre del semestre.

### 5.2 Excel estándar (openpyxl)
- Hoja «Registro»: cabecera agrupada por componente con su %, fila de pesos relativos, **fórmulas** en promedios,
  ponderado, nota final y condición, 10 filas vacías con fórmulas, resumen del aula, aprobados/desaprobados, notas bajo la
  mínima en rojo, validación 0–20, paneles fijos. Hoja «Pesos»: pesos y configuración editables (amarillo) + leyenda.
  Cambiar un peso o nota en Excel recalcula todo. Verificado con LibreOffice: 0 errores, mismos resultados que la web.

### 5.3 Excel con el formato del docente (`plantilla.py`) — QUITADO DE LA INTERFAZ (cambio 36)
- Ya no hay panel «Formato del ingeniero» ni forma de subir un formato desde la app; «Descargar Excel» siempre da el
  Excel estándar. El código del servidor (`plantilla.py`, `formato_doc.py`, endpoints `/registro/plantilla…`) sigue sin uso.
- El docente sube SU Excel (.xlsx/.xlsm vacío con logo, colores, encabezados P1, P2, EP, Promedio…); se guarda en
  `uploads/plantillas/curso_ID.xlsx`.
- **Detección:** fila de encabezados (también 2 niveles con celdas combinadas, «PRÁCTICAS (20%)» arriba y «P1 · P2 · PROM»
  abajo); sugiere qué es cada columna: N°, código, apellidos y nombres (juntos o separados), cada evaluación (por nombre,
  siglas EP/EF/C1 o número en su grupo), promedio de componente, ponderado, nota final y condición; detecta la fila
  inicial de alumnos y el pie. «Nota I Fase» = nota final; «Trabajos» = promedio de ese componente; puede ir solo con códigos.
- **Asignación editable:** tabla «Columna · En tu Excel dice · Qué se pone aquí», hoja y filas editables, «Volver a detectar»,
  avisos (evaluaciones sin columna, columnas repetidas).
- **Al descargar:** copia el archivo del docente y solo escribe valores y fórmulas en sus celdas (conserva logo, colores,
  bordes, combinadas, anchos, alturas). Notas → valores; promedios, ponderado, final y condición → **fórmulas**. Lo que la
  plantilla no muestra va en la hoja oculta «Cálculos registro» y sí cuenta. Columnas con **fórmula propia** en la 1.ª fila
  de alumnos se copian a cada fila. Si hay más alumnos que filas, inserta filas con el mismo estilo antes del pie.
  Verificado con 30 alumnos en una plantilla de 21 filas: 0 errores.
- **Formato en PDF o Word** (`formato_doc.py`, «Subir mi formato (Excel, PDF o Word)»): lee la tabla del documento (PDF con
  PyMuPDF: celdas, colores, negritas; Word: `w:tblGrid`, `w:gridSpan`, `w:vMerge`, `w:shd`…) y arma un .xlsx igual; quita
  las notas (mín. 15 filas vacías) y convierte filas resaltadas en **formato condicional** (p. ej. fila roja si Examen =
  «NSP» o vacío). «Ver el Excel armado (vacío)» lo descarga.
- Botones: «Descargar Excel (mi formato)», «Excel estándar», «Quitar mi formato».

### 5.4 Pestaña 3 · Descargar notas (`notas_demo.py`)
- Pantalla simple e interactiva: tarjetas (alumnos, aprobados, desaprobados, promedio; las 3 primeras filtran la tabla),
  buscador por nombre o código y clic en «Nota final» para ordenar (↓/↑) o en «Alumno» (A-Z). Muestra el promedio de cada
  componente (al pasar el mouse se ven sus evaluaciones); ya no está la casilla «Ver cada evaluación».
- Un solo botón: **«Descargar Excel»** (estándar con fórmulas). El CSV de la tarea ya no tiene botón (el endpoint sigue).
- Cada tarea es una evaluación del componente «Trabajos» (promedio de todas las sesiones del alumno).
- **Formato de ejemplo** (ya no está en la interfaz): como el Listado de Notas UCSM
  (CODIGO · Examen · Examen + Intervención · Asistencia · Prueba Entrada · Proyecto · Trabajos · Intervenciones · Nota I Fase;
  pesos 0.5/0.05/0.05/0.3/0.1; fila roja si no rindió el examen = NSP).
- **Datos de demostración**: se cargan SOLOS la primera vez que se abre la pestaña de un curso sin alumnos demo (sin
  botones para llenar ni quitar; el navegador recuerda que ya se cargaron). Arman el registro como el listado (Examen 50 %,
  Asistencia 5 %, Prueba de entrada 5 %, Proyecto 30 %, Trabajos 10 %, Intervenciones 0 %), inventa códigos, completa hasta
  13 alumnos con notas al azar (2 «NSP»). Las notas reales no se tocan; lo inventado se marca (`alumno.demo`, `nota.demo`).

## 6. Creación de sílabos con IA (QUITADO)

- El módulo de sílabos se quitó de la app (ver §9, cambio 32): ya no hay menú, rutas `#/silabos` ni endpoints `/api/silabos`.
  Los archivos `app/silabos.py`, `app/silabo_import.py`, `app/silabo_original.py`, `base_de_datos/schema_silabos.sql` y
  `base_de_datos/silabos.xlsx` se borraron (están en la Papelera), igual que sus respaldos y `archivos/silabos`, `textos/silabos`.

## 7. Asistente del proyecto (`chatbot.py`)

- Botón flotante **«Asistente»** abajo a la derecha en toda la app: abre una ventanita de chat (se puede agrandar, cerrar
  con Esc y empezar «Nueva conversación"). Historial guardado en el navegador.
- Responde sobre el proyecto usando SOLO este archivo (`Contexto/Chatbox_context.md`, se relee en cada mensaje) y ayuda con
  tareas generales. Usa la misma IA del `.env` (o `CHATBOT_MODEL`); sin key, modo demo-local (muestra las secciones más relacionadas).
- Respuesta en vivo (streaming), Markdown (tablas, código con botón Copiar), botón Detener.
- Va integrado en la app (`/api/chatbot/...`, `/chatbot/widget.js`) y también corre solo: `python chatbot.py` → `http://localhost:8003`.
- Consumo: cada mensaje reenvía este contexto (~10 000 tokens) + historial (últimos 20 mensajes).

## 8. Técnico

### 8.1 Stack y decisiones
- **Base de datos en Excel + archivos de texto** (ya NO hay PostgreSQL; ver §8.5) · **Python portable 3.12** dentro del
  proyecto (carpeta `python\`, con todas sus librerías) · **FastAPI** con SQL directo (sin ORM) · frontend **HTML/CSS/JS vanilla** en una sola página, servido por el mismo FastAPI · **openpyxl** (Excel) · **PyMuPDF/pypdf**
  (PDF) · Word leído/armado a mano (ZIP + XML) · `docx-preview` 0.4.1 + `jszip` 3.10.2 locales para ver el Word del estudiante.
- Sesión: token firmado HMAC (7 días) en `localStorage` (`ri_token`, `ri_docente`); claves PBKDF2-SHA256 con sal.
- Pocos archivos; BD mínima; la versión anterior (aula virtual completa, 34 tablas) está en `..\rubribetter` y **no se toca**.

### 8.2 Cómo ejecutarlo (Windows) — no hay que instalar nada en la PC
- Carpeta actual del proyecto: `D:\Proyectos\rubribetter\rubribetter\rubricas_ia`.
- **Una sola vez:** doble clic en `instalar_python.bat` (usa `instalar_python.ps1`): descarga el Python embebible oficial
  3.12.10 de python.org en `python\`, instala pip y TODAS las librerías de `requirements.txt` en `python\Lib\site-packages`
  (sin caché en AppData, sin PATH, sin registro). `python\python312._pth` incluye `Lib\site-packages` y la carpeta del
  proyecto. Para reinstalar desde cero: borrar `python\` y volver a ejecutarlo.
- **Abrir la app:** doble clic en `iniciar.bat` (si falta `python\`, lo instala) → `http://localhost:8002` (API `/api`,
  documentación `/docs`), recarga automática. En VS Code elegir el intérprete `python\python.exe` (*Python: Select Interpreter*).
- **Asistente solo:** `chatbot.bat` → `http://localhost:8003`.
- Si no hay docentes se crea `docente@ucsm.edu.pe` / `docente123`.
- `requirements.txt`: fastapi, uvicorn[standard], python-multipart, pypdf, httpx, pymupdf, openpyxl.
  Con versiones fijas (p. ej. `pymupdf==1.28.2`): `instalar_python.bat` usa `--upgrade` y sin versión instalaría PyMuPDF 2.x.

### 8.3 `.env` (no se comparte; guardar en UTF-8 o ASCII)
| Variable | Valor / ejemplo | Para qué |
|---|---|---|
| `DATOS_DIR` | (opcional) | otra carpeta para la base de datos (por defecto `base_de_datos\`; los schema*.sql siempre están en `base_de_datos\`) |
| `IA_API_KEY` | key de apinex (`sk-apx…`) | sin key → demo-local |
| `IA_BASE_URL` | `https://api.apinex.bond/v1` | la app agrega `/chat/completions` |
| `IA_MODEL` | `free/gpt-6-luna` | modelos en https://apinex.bond/models |
| `IA_MAX_TEXTO_DIRECTO` | `80000` (opcional) | caracteres que van en un solo pedido |
| `IA_TROZO_TEXTO` | `40000` (opcional) | tamaño de cada parte |
| `IA_IMAGENES_POR_LOTE` | `8` (opcional) | imágenes por pedido |
| `IA_PARALELO` | `3` (opcional) | pedidos simultáneos (1 si hay 429) |
| `IA_MAX_SALIDA` | `16000` (opcional) | tokens de respuesta al calificar (si el proveedor no lo acepta, se reintenta sin él) |
| `IA_MAX_PX` | `1280` (opcional) | lado mayor de cada imagen |
| `SECRETO` | texto largo aleatorio | firma de los tokens |
| `PUERTO` | `8002` | 8000 y 8001 los usan otros proyectos |
| `CHATBOT_PUERTO` / `CHATBOT_MODEL` | `8003` / (opcional) | asistente solo; otro modelo para el chat |

### 8.4 Archivos
```
rubricas_ia/
├─ app/
│  ├─ main.py          API FastAPI, base de datos, login, endpoints, sirve /static, incluye el asistente
│  ├─ bd.py            BASE DE DATOS EN EXCEL: tablas en memoria (SQLite) ↔ base_de_datos/*.xlsx + textos grandes en .txt
│  ├─ ia.py            cliente IA, prompts, partes/lotes en paralelo con caché, rúbrica, calificación, demo-local
│  ├─ documento.py     lectura COMPLETA de PDF/Word: texto + tablas por página, solo zonas visuales como imagen
│  ├─ word.py          Word (.docx) a mano (ZIP + XML): rúbrica y piezas reutilizables
│  ├─ registro.py      registro de notas: componentes, alumnos, notas, Excel con fórmulas
│  ├─ notas_demo.py    pestaña «Descargar notas»: datos de demostración y formato de ejemplo
│  ├─ formato_doc.py   formato de notas en PDF/Word → Excel con el mismo diseño
│  └─ plantilla.py     Excel con el formato del docente: detecta columnas y lo llena sin cambiar su diseño
├─ static/  index.html (página única) · app.js (toda la interfaz, rutas con #) · app.css · vendor/ (jszip, docx-preview)
├─ chatbot.py          asistente: API /api/chatbot, botón flotante (/chatbot/widget.js) y modo independiente (:8003)
├─ Contexto/Chatbox_context.md   ESTE archivo: contexto único del asistente
├─ requirements.txt · .env · .vscode/settings.json (oculta __pycache__, .env, etc. en VS Code)
├─ uploads/            se crea solo: guias/, trabajos/tarea_<id>/, cache/, plantillas/
├─ base_de_datos/      LA BASE DE DATOS: schema.sql (13 tablas: 9 de rúbricas + 4 del registro) y schema_silabos.sql
│                      (15 tablas, BD aparte) con la estructura (NO borrar) + rubricas_ia.xlsx, silabos.xlsx, textos/,
│                      archivos/, respaldos/ (se crean solos). Antes se llamaba datos/: la app la mueve sola la 1.ª vez
├─ python/             Python portable con todas las librerías (lo crea instalar_python.bat)
└─ iniciar.bat · instalar_python.bat + instalar_python.ps1 · chatbot.bat
```
- Estilo del código: comentarios de UNA línea y generales (`#` Python, `//` JS, `/* */` CSS, `-- ` SQL); sin docstrings.

### 8.5 Base de datos: Excel + archivos de texto (13 tablas principales + 15 de sílabos)
- **Dónde:** `base_de_datos\rubricas_ia.xlsx` (una hoja por tabla, fila 1 = columnas; hoja «Info» con el resumen) y
  `base_de_datos\silabos.xlsx`. Textos de más de 1000 caracteres (texto de guías y trabajos, comentarios, sumillas, JSON grandes)
  van a `base_de_datos\textos\<base>\<tabla>\<id>.<columna>.txt` y la celda dice `→ archivo: textos/…`. Archivos guardados en la
  base (el PDF/Word de un sílabo importado) en `base_de_datos\archivos\silabos\…`. Respaldo del Excel al arrancar en
  `base_de_datos\respaldos\` (las 10 últimas copias).
- **Cómo funciona (`app/bd.py`):** al arrancar se crean las tablas de `base_de_datos\schema.sql` / `schema_silabos.sql` EN MEMORIA con
  SQLite (viene dentro de Python) y se llenan con el Excel. El SQL de la app sigue igual (estilo PostgreSQL) y se traduce
  (`%s` → `?`, `= ANY(%s)` → `IN (…)`, `DELETE … USING` → subconsulta, alias en UPDATE/DELETE). Filas como diccionarios;
  tipos especiales: BOOL (verdadero/falso), FECHA (ISO con hora de Lima, `datetime`), JSON y LISTA (se devuelven como
  dict/list), BLOB (bytes). Cada sentencia se guarda sola; `with c.transaccion():` agrupa varias (guardar criterios,
  registro de notas, sílabo, datos demo, borrar tareas). Al terminar cada petición que cambió algo se vuelve a escribir el
  Excel (y solo los .txt que cambiaron); un hilo en segundo plano y el cierre de la app también guardan.
- **Cuidado:** no editar el Excel con la app abierta (la app lo sobrescribe). Si el Excel está abierto en otro programa y no
  se puede guardar, la consola avisa y la app reintenta sola (los datos siguen en memoria).
- Los datos de la época de PostgreSQL no se migraron (ya no estaba instalado): la base empezó vacía.
```
docente -< curso -< tarea - rubrica -< criterio -< nivel
                    tarea -< entrega - calificacion -< calificacion_detalle
curso -< componente -< evaluacion (tarea_id opcional) · curso -< alumno · evaluacion/alumno -< nota
```
| Tabla | Campos clave |
|---|---|
| `docente` | nombres, correo (único), clave_hash |
| `curso` | docente_id, nombre, codigo, periodo, nota_minima (10,5), vacias_cero, redondear, plantilla_nombre, plantilla_ruta, plantilla (JSON) |
| `tarea` | curso_id, titulo, guia_nombre, guia_ruta, guia_texto, guia_paginas, exigencia |
| `rubrica` | tarea_id (única), estado, origen, puntaje_max 20, instrucciones, modelo, modo `TEXTO`/`IMAGENES`, imagenes_vistas |
| `criterio` | rubrica_id, orden, nombre, descripcion, peso (múltiplo de 5) |
| `nivel` | criterio_id, orden, nombre, proporcion (1 / 0.75 / 0.5 / 0), descriptor |
| `entrega` | tarea_id, estudiante, codigo, archivo_nombre, archivo_ruta, texto, alumno_id |
| `calificacion` | entrega_id (única), rubrica_id (ON DELETE CASCADE), nota, estado `BORRADOR`/`CONFIRMADA`, comentario, modelo, modo (NULL = docente), exigencia |
| `calificacion_detalle` | calificacion_id, criterio_id, nivel_id, justificacion, fuente `IA`/`DOCENTE` |
| `componente` | curso_id, orden, nombre, peso % (suman 100) |
| `evaluacion` | componente_id, orden, nombre, peso relativo (1), tarea_id (única, opcional) |
| `alumno` | curso_id, codigo (único por curso), nombres, demo |
| `nota` | evaluacion_id + alumno_id (únicos), valor 0–20 (solo las escritas a mano), demo |
- Al borrar tarea o curso se borran primero sus trabajos y sus archivos de `uploads/`.

### 8.6 API (`/api`, cabecera `Authorization: Bearer <token>`; descargas/iframes aceptan `?t=token`)
| Método | Ruta | Uso |
|---|---|---|
| POST | `/registro` · `/login` | cuenta → `{token, docente}` |
| GET | `/estado` | modelo de IA activo |
| GET/POST · DELETE | `/cursos` · `/cursos/{id}` | cursos del docente |
| GET/POST | `/cursos/{id}/tareas` | tareas (POST multipart: `titulo` + `guia` PDF opcional) |
| GET/PATCH/DELETE | `/tareas/{id}` | detalle con rúbrica · `{exigencia}` · borrar |
| POST/GET | `/tareas/{id}/guia` | subir / ver guía PDF |
| POST | `/tareas/{id}/rubrica/generar` | `{instrucciones, n_criterios, modo}` → BORRADOR |
| POST | `/tareas/{id}/rubrica/criterio` | `{criterio, otros, indicacion}` → criterio rehecho (no guarda); declarada ANTES de `/rubrica/{accion}` |
| PUT | `/tareas/{id}/rubrica` | guardar edición (valida múltiplos de 5 y suma 100) |
| POST | `/tareas/{id}/rubrica/publicar` · `/despublicar` | estado |
| GET | `/tareas/{id}/rubrica.docx` · `/tareas/{id}/notas.csv` | rúbrica en Word · notas de la tarea (`;`) |
| GET/POST | `/tareas/{id}/entregas` | listar / subir trabajos (multipart `archivos`) |
| PATCH/DELETE | `/entregas/{id}` | nombre/código del estudiante · borrar |
| GET | `/entregas/{id}/archivo` · `/entregas/{id}/calificacion` | ver trabajo · detalle para revisar |
| POST | `/entregas/{id}/calificar-ia` · `/calificar-ia/en-vivo` | `{modo, exigencia?}` → propuesta BORRADOR · versión NDJSON |
| PUT | `/entregas/{id}/calificacion` | `{detalles:[{criterio_id,nivel_id}], quitar, comentario, confirmar}` |
| POST | `/entregas/{id}/reabrir` | volver a BORRADOR |
| GET/PUT | `/cursos/{id}/registro` | `{config, componentes, alumnos, notas}` (id negativos = nuevos) |
| GET | `/cursos/{id}/registro.xlsx` | Excel (`?formato=estandar` fuerza el estándar) |
| POST/PUT/DELETE | `/cursos/{id}/registro/plantilla` | subir Excel del docente · `{columnas:[{col, uso}], fila_inicio}` · quitar |
| POST | `/cursos/{id}/registro/plantilla/detectar` · `/plantilla/ejemplo` | volver a detectar · usar formato de ejemplo |
| GET | `/cursos/{id}/registro/plantilla.xlsx` · `/registro/formato-ejemplo.xlsx` | Excel armado vacío · ejemplo vacío |
| POST/DELETE | `/cursos/{id}/registro/demo` | llenar / quitar datos de demostración |
| GET/POST | `/chatbot/info` · `/chatbot/chat` | asistente: contexto y modelo · chat (NDJSON `delta`/`fin`/`error`) |

### 8.7 Interfaz (`static/app.js`)
- Rutas: `#/curso/ID` · `#/curso/ID/registro` · `#/curso/ID/descargar` · `#/tarea/ID/rubrica` · `#/tarea/ID/notas` ·
  `#/tarea/ID/notas/EID` · `#/tarea/ID/descargar`.
- **Diseño (colores UCSM):** barra lateral siempre oscura (como el aula virtual) con el curso activo en verde y un check;
  acento verde UCSM (`#00843d`, vivo `#00a651`); botones con íconos automáticos según su texto (`decorarBotones` en
  `app.js`: + Nuevo, Eliminar, Generar/Calificar con IA, Guardar, Publicar, Descargar…); eliminar = botón rojo discreto y
  el modal de confirmación usa botón rojo; avisos arriba a la derecha (no tapan al asistente).
- **Modo claro / oscuro:** botón sol/luna en la barra superior (y en el login); se guarda en el navegador (`ri_tema`); si nunca
  se eligió, sigue al sistema. `index.html` pone `<html data-theme>` antes de pintar; el CSS usa `:root[data-theme="dark"]`.
  El asistente también sigue el modo elegido. En celular la barra lateral se abre por encima con el botón del menú.
- Revisión: PDF en iframe; un .docx se dibuja tal cual (páginas, estilos, tablas, imágenes) con docx-preview, zoom −/Ajustar/+,
  «Ver texto» (lo que lee la IA) y «Word» (descarga). Tooltips con atributo `data-tip`.

## 9. Historia, cambios y pendientes

- **Versión anterior** (RubriBetter completo): aula virtual con estudiantes, coordinador, calibración entre docentes,
  alertas de riesgo académico, rutas remediales, 34 tablas. Se sintió demasiado complejo → se reenfocó en una carpeta nueva.
- **Cambios en orden:** 1) proyecto simple separado · 2) IA por `.env` (apinex) · 3) pesos múltiplos de 5 · 4) generar
  normal/optimizado · 5) regenerar un criterio · 6) sin emojis · 7) calificar normal/optimizado con tooltips ·
  8) documentos completos por partes/lotes con caché · 9) calificación ceñida a descriptores, exigencia y calificación en vivo ·
  10) deseleccionar nivel con 2.º clic · 11) rúbrica en Word · 12) sílabos con IA (BD aparte) · 13) registro de notas con
  Excel con fórmulas · 14) Excel con formato del docente · 15) importar sílabos y cuadros naranjas · 16) pestaña Descargar
  notas (formato de ejemplo, datos demo) · 17) corrección al eliminar tarea/curso con trabajos calificados ·
  18–19) sílabo con formato original idéntico · 20) asistente `chatbot.py` con botón flotante y contexto único ·
  21) calificación más estricta: verificación de la guía punto por punto + topes por exigencia (`aplicar_exigencia`) ·
  22) interfaz con colores UCSM (verde), modo claro/oscuro con botón, barra superior, pasos 1-2-3 y cuadros de IA verdes ·
  23) estilo sobrio e institucional: sin degradados, brillos ni íconos de «chispa»; sin el modelo de IA en la barra superior ·
  24) sin PostgreSQL: base de datos en Excel + textos (`app/bd.py`, carpeta `base_de_datos\`) y Python portable dentro del
  proyecto (`python\`, `instalar_python.bat`, `iniciar.bat`) · 25) limpieza y optimización: código muerto fuera,
  ayudantes para código repetido, comentarios de una línea; se quitaron `scripts aparte/`, `.env.example` y `.gitignore`
  (el comportamiento de la app es idéntico, verificado endpoint por endpoint y pantalla por pantalla) · 26) la carpeta
  `datos\` pasó a llamarse `base_de_datos\` y contiene también `schema.sql` y `schema_silabos.sql` · 27) se quitaron los
  botones «optimizado» (solo queda «Generar/Calificar con IA»), el chip del modelo en la rúbrica y el cuadro «Lo que la IA vio» · 28) «Descargar notas» simplificado: tarjetas que
  filtran, buscador, orden por nota, 2 botones de Excel, «Formato del ingeniero» en la esquina y datos demo automáticos. · 29) calificación con IA robusta: ya no
  falla si la IA omite criterios o usa ids de nivel ajenos (junta intentos, repara JSON cortado, 3 intentos) ·
  30) verificación completa (API, IA simulada, Excel recalculado y navegador): en los PDF las tablas e imágenes quedan en su
  lugar del texto y las celdas conservan los espacios (`documento.py`; el sílabo PDF se importa 15/15); el registro permite
  quitar un alumno y reusar su código en el mismo guardado (y un choque da 422 claro, no error 500); un «Promedio» suelto
  en el formato del docente se toma como promedio ponderado; `requirements.txt` con versiones fijas (PyMuPDF 2.x no
  detecta tablas vacías ni separa palabras en celdas) · 31) se quitaron de la cabecera del curso los botones «Registro de
  notas» y «Descargar notas» (queda «+ Nueva tarea») · 32) se quitó el módulo «Creación de sílabos con IA» (menú lateral
  «Escuela», rutas, endpoints y su base de datos; ver §6) · 33) en «3 · Descargar notas» se quitó el botón «Excel con mi
  formato»: queda «Descargar Excel» (estándar) y un ícono de lápiz «Formato del ingeniero» que abre el panel del formato
  propio (subir Excel/PDF/Word y «Descargar con mi formato») · 34) en «2 · Calificar trabajos» se quitaron el selector
  «Nivel de exigencia» y «Calificar pendientes con IA» (lote): el docente entra trabajo por trabajo, califica con IA y con
  su criterio; la exigencia se elige en la revisión · 35) en «3 · Descargar notas» se quitó la casilla «Ver cada evaluación» · 36) se quitó el panel «Formato del ingeniero» (y su ícono de lápiz): en
  «3 · Descargar notas» solo queda «Descargar Excel» (estándar).
- **Pendientes / siguientes pasos:** confirmar si `free/gpt-6-luna` acepta imágenes; piloto con trabajos reales (tiempo
  ahorrado y coincidencia nota IA vs. docente); duplicar una rúbrica publicada como nuevo borrador (hoy hay que despublicar);
  exportar la rúbrica a PDF; OCR para PDF escaneados.

## 10. Pitch (3 min, 3 integrantes)

1. **Problema (0:00–0:40):** "¿Cuánto tarda un docente en calificar un informe de 40 páginas? Multiplíquenlo por 40 alumnos,
   4 secciones y cada práctica del semestre." Retroalimentación tardía, criterio que cambia, horas pasando notas a Excel.
   "Queremos que el docente dedique ese tiempo a enseñar, no a llenar cuadros."
2. **Solución (0:40–1:50):** sube la guía → la IA propone la rúbrica en segundos → la edita, rehace un criterio, la publica
   o la descarga en Word → sube los trabajos → «Calificar con IA» con pantallita en vivo → elige la exigencia → revisa,
   cambia un nivel con un clic y confirma.
3. **Diferenciadores y avance (1:50–3:00):** (1) lee el documento completo: 100+ páginas y 60 imágenes por partes y en
   paralelo, solo las zonas visuales como imagen → menos costo sin perder nada; (2) registro de notas resuelto: estructura
   con porcentajes, notas que llegan solas, ponderado al instante y Excel con fórmulas, incluso en el formato de la escuela.
   MVP de punta a punta; siguiente paso: piloto.
   Cierre: "La IA propone; el docente decide. Calificar con más criterio y en menos tiempo."

## 11. Preguntas frecuentes y problemas comunes

- **`ModuleNotFoundError` (p. ej. `pypdf`):** se está usando otro Python → abrir con `iniciar.bat`, o en VS Code elegir el
  intérprete `python\python.exe` (*Python: Select Interpreter*). Si falta una librería: volver a ejecutar `instalar_python.bat`.
- **«No se pudo guardar rubricas_ia.xlsx: ¿está abierto en Excel?»:** cerrar el Excel; la app reintenta sola.
- **Recuperar datos:** cerrar la app y copiar un archivo de `base_de_datos\respaldos\` sobre `base_de_datos\rubricas_ia.xlsx`.
- **La página se ve vieja:** Ctrl+F5.
- **Error 429 de la IA:** límite de velocidad → bajar `IA_PARALELO` a 1; la app ya reintenta con espera.
- **«La IA no devolvió un JSON válido: faltan o son inválidos los criterios [..]»:** la IA omitía criterios o ponía un
  `nivel_id` ajeno (pasa más cuando los ids son altos, tras regenerar varias veces). Corregido en `ia.py`
  (`validar_calificacion`, `_preguntar`, `_json`); si aún sale tras 3 intentos, volver a calificar.
- **"El modelo no acepta imágenes":** poner en `IA_MODEL` (.env) un modelo con visión (ya no hay botones «optimizado»).
- **¿Cuánto cuesta calificar?** ~70 000 tokens un informe de 100 páginas en optimizado; ~110 000 con 60 imágenes; recalificar
  el mismo trabajo usa la caché. Límite apinex: 10M tokens/día.
- **La IA puso nota alta a un trabajo incompleto:** recalificar (las notas ya guardadas no cambian solas); revisar en el
  comentario la lista «Requisitos de la guía» y, si un requisito quedó mal marcado, ajustar el nivel a mano.
- **¿Por qué una nota no aparece en el registro?** Solo cuentan calificaciones **confirmadas**.
- **¿Por qué no puedo editar la rúbrica?** Está publicada → «Editar (despublicar)», solo si no hay trabajos calificados con ella.
- **¿Por qué los pesos se ajustan solos?** Deben ser múltiplos de 5 y sumar 100 (`pesos_de_5`).
- **¿La IA decide la nota?** No: propone (BORRADOR) y el docente confirma. Lema: la IA propone; el docente decide.
- **Ver la BD:** abrir `base_de_datos\rubricas_ia.xlsx`. **Empezar de cero:** cerrar la app y borrar en
  `base_de_datos\` los .xlsx y las carpetas textos, archivos y respaldos (NO los schema*.sql); al abrir se crean vacíos.
- **No veo el botón del asistente:** reiniciar con `iniciar.bat` y Ctrl+F5 (el botón lo carga `/chatbot/widget.js`).
