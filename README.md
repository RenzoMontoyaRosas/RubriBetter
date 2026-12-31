# RubriBetter: rúbricas y calificación con IA

Sistema web para **docentes** que automatiza la evaluación con IA: la IA lee la guía (PDF) y genera la rúbrica, califica
los trabajos (PDF/Word) con justificación por criterio y el docente revisa y confirma. Las notas pasan a un registro con
promedio ponderado y se descargan en Excel con fórmulas. **La IA propone; el docente decide.**

Proyecto universitario **grupal** (3 integrantes, equipo «Los Proyectados») del curso Innovación y Emprendedurismo,
Ingeniería de Sistemas, Universidad Católica de Santa María (Arequipa, Perú), 2026-II.

> **Contexto completo** (funcionalidades, IA, BD, API, historial, pitch, preguntas frecuentes):
> [`Contexto/Chatbox_context.md`](Contexto/Chatbox_context.md). Es el archivo que usa el asistente y el que se pega al
> inicio de un chat nuevo. Cualquier cambio del proyecto se documenta allí.

![Rúbrica generada a partir de una guía en PDF](docs/rubrica.png)

## Funcionalidades

- **Rúbrica con IA** desde la guía PDF (texto + imágenes + tablas), edición en cuadrícula,
  regenerar un criterio, publicar y descargar en Word.
- **Calificación con IA** por trabajo o en lote, con 2 niveles de exigencia (Alto: revisión minuciosa y estricta; Bajo: todo debe estar, perdona errores pequeños) y pantallita de progreso en vivo; revisión con
  el documento al lado y confirmación de la nota.
- **Detección de IA y autoría** al calificar: % de IA según detectores estadísticos (GPTZero, Sapling, Winston AI;
  los que tengan clave en `.env`), estimación local por estilo si no hay ninguno, y metadatos del archivo (tiempo de
  edición, veces guardado, sesiones, autor, mismo archivo de origen que otro alumno). Es un indicio, no una prueba.
- **Documentos completos** sin límite de páginas: por partes y lotes en paralelo, con caché para no pagar dos veces.
- **Registro de notas del curso** con componentes y pesos, Excel estándar con fórmulas o en el **formato del docente**
  (Excel, PDF o Word).
- **Asistente del proyecto**: botón flotante «Asistente» en toda la app (`chatbot.py`).

## Ejecutar (Windows) — sin instalar nada en la PC

1. **Una sola vez:** doble clic en `instalar_python.bat`. Descarga el Python portable oficial (3.12, python.org) en la
   carpeta `python\` del proyecto e instala ahí mismo todas las librerías de `requirements.txt`
   (`python\Lib\site-packages`). No toca el sistema (ni PATH, ni registro, ni AppData).
2. **Para abrir la app:** doble clic en `iniciar.bat` → `http://localhost:8002` (API en `/api`, docs en `/docs`).
   Si falta el Python portable, `iniciar.bat` lo instala solo. Ctrl+C en la ventana para detenerla.
   En VS Code, elige el intérprete `python\python.exe` (*Python: Select Interpreter*) y el botón Run también sirve.

- Cuenta de prueba (se crea si no hay docentes): `docente@ucsm.edu.pe` / `docente123`.
- Asistente solo (sin la app): `chatbot.bat` → `http://localhost:8003`.
- Ver o revisar los datos: abrir `base_de_datos\rubricas_ia.xlsx` (con la app cerrada si lo vas a editar).
- Si la página se ve vieja: Ctrl+F5.

## Base de datos: Excel + archivos de texto (ya no hay PostgreSQL)

Todo está en la carpeta `base_de_datos\` (los datos se crean solos):

| Qué | Dónde |
|---|---|
| Rúbricas, cursos, trabajos, notas, registro | `base_de_datos\rubricas_ia.xlsx` (una hoja por tabla; la hoja «Info» resume) |
| Textos grandes (texto de guías y trabajos, comentarios largos, sumillas…) | `base_de_datos\textos\<base>\<tabla>\<id>.<columna>.txt` — la celda dice `→ archivo: …` |
| Copias de seguridad (una al arrancar, se guardan las 10 últimas) | `base_de_datos\respaldos\` |
| Estructura de las tablas (no borrar) | `base_de_datos\schema.sql` (13 tablas) |

- La app carga el Excel al arrancar (en memoria, con SQLite que viene dentro de Python) y lo **vuelve a escribir cada vez
  que algo cambia**. El código está en `app/bd.py`.
- **No edites el Excel con la app abierta** (la app lo sobrescribe). Si está abierto en Excel y no se puede guardar, la
  consola avisa y la app reintenta sola (los datos siguen en memoria).
- Los archivos subidos (guías, trabajos, formatos de Excel) siguen en `uploads\`.

## `.env`

Copia `.env.example` como `.env` y completa tus claves. Sin clave, la app funciona en modo demo (reglas, sin IA real).

```
IA_API_KEY=            # sin key → modo demo-local (reglas, sin IA real)
IA_BASE_URL=https://api.apinex.bond/v1
IA_MODEL=free/gpt-6-luna
SECRETO=texto-largo-aleatorio
PUERTO=8002
```
Proveedores de respaldo (en cadena: si el principal falla —caído, sin cupo diario, no acepta imágenes o el pedido
es muy grande— el mismo pedido, con todo lo ya analizado, pasa al siguiente). `IA_n_MODEL` es opcional: si falta, se
elige solo un modelo del proveedor.
```
IA_2_API_KEY=          # Google AI Studio (Gemini, lee imágenes) — aistudio.google.com/apikey
IA_2_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai
IA_3_API_KEY=          # Groq — console.groq.com/keys
IA_3_BASE_URL=https://api.groq.com/openai/v1
IA_4_API_KEY=          # OpenRouter (modelos :free) — openrouter.ai/settings/keys
IA_4_BASE_URL=https://openrouter.ai/api/v1
```
Opcionales: `DATOS_DIR` (otra carpeta para los datos), `IA_MAX_TEXTO_DIRECTO`, `IA_TROZO_TEXTO`, `IA_IMAGENES_POR_LOTE`,
`IA_PARALELO`, `IA_MAX_PX`, `CHATBOT_PUERTO`, `CHATBOT_MODEL` (detalle en `Contexto/Chatbox_context.md` §8.3).
Detectores de IA (opcionales; se usan los que tengan clave y se promedian; cada texto se consulta una sola vez):
```
SAPLING_API_KEY=       # sapling.ai: gratis 50 000 caracteres/día, soporta español
GPTZERO_API_KEY=       # gptzero.me (de pago)
WINSTON_API_KEY=       # gowinston.ai: 2 500 créditos gratis (1 crédito por palabra)
DETECTORES_IA=1        # 0 = no consultar detectores externos
```
Si un detector se queda sin cupo (límite diario/mensual o prueba vencida) se pausa hasta el día siguiente y, si no
queda ninguno, se usa la estimación gratuita: la IA del sistema (`IA_API_KEY`) + el análisis de estilo.
Hive (ahora Deploy) no ofrece detección de texto en su plan gratuito: solo imágenes, video y audio (Enterprise).

## Estructura

```
app/        main.py (API) · bd.py (base de datos en Excel) · ia.py · documento.py · word.py · registro.py
            plantilla.py · formato_doc.py · notas_demo.py
docs/       captura para este README
static/     index.html · app.js · app.css · vendor/ (jszip, docx-preview)
chatbot.py  asistente (botón flotante en la app + modo independiente)
Contexto/   Chatbox_context.md (contexto único del proyecto)
uploads/    guías, trabajos, caché de la IA y formatos de Excel (se crea solo)
base_de_datos/  rubricas_ia.xlsx, textos/, archivos/, respaldos/ + schema.sql (estructura)
python/     Python portable con todas sus librerías (lo crea instalar_python.bat)
iniciar.bat · instalar_python.bat (+ .ps1) · chatbot.bat
```

Stack: Python portable 3.12 + FastAPI · base de datos en Excel (openpyxl) con SQL directo sobre SQLite en memoria · HTML/CSS/JS vanilla · IA compatible con OpenAI (apinex).

Estilo del código: comentarios de una sola línea y generales (`#` en Python, `//` en JS, `/* */` en CSS, `--` en SQL).
