# Match_view / Fut_base — herramienta manual para Preferente

Herramienta manual para entrenadores: registro de eventos de partido,
etiquetado en vivo y sobre vídeo, y dashboard postpartido con datos
puestos a mano por el usuario. Regional Preferente de Navarra,
temporada 2026/2027, jornadas 1 a 30.

**No hay análisis automático de vídeo.** No se carga ningún modelo,
no se detectan jugadores ni balón, y no se generan tiros, córneres ni
goles solos. Todo lo de YOLO y análisis automático de vídeo queda
exclusivo para el proyecto Game-view, que está en pausa en el commit
`800e138`. Esta versión manual está en `main` desde el commit
`96383ee`.

## Ejecutar la aplicación

En Windows, instala las dependencias de Python y ejecuta la app
(`match.py`):

```powershell
py -m pip install -r requirements.txt
py -m streamlit run match.py
```

`requirements.txt` incluye `openpyxl`, necesario para leer
`Plantillas preferente.xlsx` (alineaciones de los 16 equipos).
Sin él, la app no arranca.

La app tiene 3 pantallas: Configurar (alineaciones), Partido
(vídeo + botonera en una sola pantalla) y Resultados postpartido.

## Acceso

La pantalla de acceso pide una llave. Se lee de la variable de entorno
`MATCH_VIEW_PASSWORD` o de los secrets de Streamlit
(`.streamlit/secrets.toml`).

## Cómo se marca un partido

Todo se marca en la pantalla única **Partido**, que es HTML
(`partido_html/index.html`, con el aspecto oscuro de Game-view como
referencia), con el mismo registro unificado, validado por
`manual_events.py` en Python antes de guardar nada.

### Vídeos de más de 5 GB, sin subirlos al servidor

El vídeo **no se sube al servidor Streamlit**. En la pantalla Partido
pulsas «Seleccionar vídeo» (o arrastras el archivo sobre el
reproductor) y el navegador lo reproduce directamente desde tu disco
con `URL.createObjectURL(file)`, en streaming, sin cargarlo entero en
memoria de Python. Por eso soporta archivos de más de 5 GB sin límite
práctico de tamaño: el límite es tu disco y que el navegador pueda
reproducir el códec (MP4/H.264, MOV y WebM suelen funcionar; algunos
MKV/AVI no, según el códec). Es la única vía de vídeo: la antigua
ruta local con servidor de rangos se retiró el 2026-12-11 porque
duplicaba el botón «Seleccionar vídeo».

La pantalla es una cabina de análisis pensada para no hacer scroll
en escritorio: registro de marcadores y marcador a la izquierda,
vídeo grande en el centro con sus controles debajo, panel de
herramientas a la derecha (equipo y periodo, jugadores por dorsal,
campo en miniatura con las zonas Z1 a Z9 clicables y la botonera de
los 14 tipos agrupada por categorías con color propio: ataque,
defensa y posesión, disciplina, cambios y pase) y línea de tiempo
abajo, con un carril por equipo, marcas cada 10 minutos, cada
marcador en su minuto y línea de reproducción; clic en un carril
para saltar en el vídeo y clic en una marca para ir a ese marcador.
En móvil se apila y hace scroll.

Como el HTML sí lee el tiempo del reproductor, el minuto de partido
se calcula solo (tiempo de vídeo − saque) y ya no hay que escribir el
MM:SS a mano; el campo sigue siendo corregible. La sustitución y el
pase piden un segundo jugador (el que entra y el receptor). El
registro permite «Ir a» el tiempo de vídeo de un marcador, editarlo
(carga sus valores y se guardan los cambios pulsando el botón del
tipo), borrarlo y deshacer el último.

El cronómetro en vivo y el selector de fuente del minuto
(🎥 Vídeo / ⏱️ Cronómetro) viven dentro de la propia pantalla HTML,
bajo el reproductor: desde vídeo se guardan el minuto de partido y
el tiempo de vídeo; desde el cronómetro se guarda su minuto y no se
guarda tiempo de vídeo, así que se puede marcar en vivo sin vídeo.

Limitación honesta: si seleccionas el archivo en la pantalla HTML y
cambias de pantalla, al volver hay que seleccionarlo otra vez (el
navegador no conserva el archivo entre pantallas y ya no hay segunda
vía por ruta local). Nada se detecta solo en ningún caso.

### 14 tipos de marcador

Gol, tiro a puerta, tiro fuera, córner, falta, tarjeta amarilla,
tarjeta roja, fuera de juego, sustitución, parada del portero,
pérdida, recuperación, pase y centro. Cada marcador lleva minuto,
equipo, jugador (de la alineación), zona si se conoce y nota
opcional. La amarilla y la roja van separadas. La sustitución es
solo un marcador: no mueve jugadores entre el XI y el banquillo.
Todos los marcadores se pueden editar y borrar después.

### Posesión

**La posesión no se calcula.** Los marcadores son hechos puntuales,
no posesión continua, y calcularla por el tiempo entre marcadores
sería inventar datos. Si el usuario quiere, puede introducir una
posesión estimada, que queda siempre etiquetada así: estimada por
el usuario, no medida.

## Guardado de partidos

Los partidos se guardan en la carpeta `partidos/`, un archivo JSON
por partido (`YYYY-MM-DD_Local_vs_Visitante_Jnn.json`), y se pueden
reabrir desde la pantalla de resultados, también con 0 eventos.
Guardar el mismo partido actualiza su archivo; otro partido con el
mismo nombre no se sobrescribe.

## Resultados e informe

La pantalla **Resultados** abre con el marcador y los minutos de los
goles, y sigue con comparativa visual de ambos equipos (tiros, tiros a
puerta, córners, centros, faltas, pérdidas, recuperaciones, paradas y
posesión estimada si el usuario la introdujo, siempre etiquetada como
estimada y no medida), momento del partido por tramos de 15 minutos,
eficiencia (conversión gol/tiro y porcentaje de tiros a puerta),
balón parado, disciplina, mapa de tiros, actividad por zonas,
jugadores destacados y red de pases si hay pases registrados. Todo
sale solo de marcadores manuales; del balón parado no se afirma el
origen de ningún tiro o gol.

Debajo va la **lista de clips por minuto** para revisar cada acción en
la cabina de Partido. No son archivos de vídeo: el vídeo nunca sale
del ordenador del usuario, así que la lista solo dice qué minuto
abrir.

Descargas, pensadas para entrenadores sin conocimiento técnico:

- **Descargar informe PDF**: informe presentable con marcador,
  comparativa, momento, eficiencia, balón parado, disciplina,
  jugadores destacados y lista de clips.
- **Descargar datos del partido**: los marcadores en una tabla
  sencilla (CSV con las columnas históricas de la app).
- **Descargar lista de clips**: texto plano con minuto, acción,
  equipo, jugador, zona y nota.

La tabla editable de marcadores queda plegada al final, solo para
corregir; al editar una celda, el informe se actualiza. Guardar y
abrir partidos sigue funcionando desde Resultados.

## Archivos

| Archivo | Qué es |
| --- | --- |
| `match.py` | Aplicación Streamlit manual (1.455 líneas) |
| `partido_html/index.html` | Cabina Partido en HTML: vídeo local sin subida (>5 GB), botonera agrupada, registro y línea de tiempo |
| `manual_events.py` | Marcadores: 14 tipos, validación, zonas Z1–Z9 |
| `manual_reports.py` | Analítica de Resultados, informe PDF, datos del partido, lista de clips y guardado en `partidos/` |
| `tests/test_manual_events.py` | 15 tests |
| `tests/test_manual_reports.py` | 21 tests |
| `tests/test_partido_componente.py` | 15 tests de los eventos del componente HTML |
| `Plantillas preferente.xlsx` | Plantillas de los 16 equipos de Preferente |
| `partidos/` | Partidos guardados, un JSON por partido |

Verificación de la cabina Partido y del rediseño de Resultados
(2026-12-11, solo en local): `compileall` sin errores, **51 tests,
todos OK (1 saltado)**, sintaxis JS comprobada con Node, AppTest con
Streamlit 1.68.0 sin excepciones en las 3 pantallas y capturas de
escritorio con datos de demostración. No se probó todavía con un
vídeo real de más de 5 GB en el navegador: eso queda para probarlo
en local con un partido grande de verdad.

## Limpieza YOLO, hecha

La limpieza se hizo el 2026-12-11. En el repo solo queda el
Streamlit manual: `match.py`, `partido_html/index.html`,
`manual_events.py`, `manual_reports.py`,
`Plantillas preferente.xlsx`, los tests manuales y `partidos/`. No hay modelos, datasets ni tracking.
Todo lo de YOLO y análisis automático de vídeo queda exclusivo
en Game-view.
