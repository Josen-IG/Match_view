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
MKV/AVI no, según el códec). Como segunda vía sigue la ruta local: si
indicas la ruta del archivo en este equipo, la app lo sirve en local
con rangos HTTP y la pantalla HTML lo reproduce desde esa URL.

Como el HTML sí lee el tiempo del reproductor, el minuto de partido
se calcula solo (tiempo de vídeo − saque) y ya no hay que escribir el
MM:SS a mano; el campo sigue siendo corregible. Debajo del vídeo van
los controles −5/−1/+1/+5 segundos, el banquillo, equipo, periodo,
jugador de la alineación, zona Z1 a Z9, nota opcional y la botonera
de los 14 tipos. La sustitución y el pase piden un segundo jugador
(el que entra y el receptor). La lista cronológica de marcadores
permite «Ir a» el tiempo de vídeo de un marcador, editarlo (carga sus
valores y se guardan los cambios pulsando el botón del tipo),
borrarlo y deshacer el último.

El cronómetro en vivo sigue en la cabecera de la pantalla Partido,
con el selector **Fuente del minuto al marcar** (Vídeo por defecto, o
Cronómetro en vivo): desde vídeo se guardan el minuto de partido y el
tiempo de vídeo; desde el cronómetro se guarda su minuto y no se
guarda tiempo de vídeo, aunque pulses la botonera HTML.

Limitación honesta: si seleccionas el archivo en la pantalla HTML y
cambias de pantalla, al volver hay que seleccionarlo otra vez (el
navegador no conserva el archivo entre pantallas). Con la ruta local
no pasa eso. Nada se detecta solo en ningún caso.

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

## Dashboard y exportación

El dashboard postpartido usa solo los datos manuales: marcador,
conteos por tipo y equipo, conteos por zona, mapa de tiros, mapa de
zonas y red de pases (solo si hay pases marcados).

Exportación desde `manual_reports.py`:

- **CSV** con las mismas columnas históricas, para no romper Power BI.
- **JSON** del partido completo.
- **Excel** (Eventos / Resumen / Alineaciones).
- **PDF** (marcador, conteos y timeline).

## Archivos

| Archivo | Qué es |
| --- | --- |
| `match.py` | Aplicación Streamlit manual (1.411 líneas) |
| `partido_html/index.html` | Pantalla Partido en HTML: vídeo local sin subida (>5 GB), botonera y lista de marcadores |
| `manual_events.py` | Marcadores: 14 tipos, validación, zonas Z1–Z9 |
| `manual_reports.py` | Exportación CSV/JSON/Excel/PDF y guardado en `partidos/` |
| `tests/test_manual_events.py` | 15 tests |
| `tests/test_manual_reports.py` | 18 tests |
| `tests/test_partido_componente.py` | 13 tests de los eventos del componente HTML |
| `Plantillas preferente.xlsx` | Plantillas de los 16 equipos de Preferente |
| `partidos/` | Partidos guardados, un JSON por partido |

Verificación de la pantalla Partido en HTML (2026-12-11, solo en
local): `compileall` sin errores, **46 tests, todos OK (2 saltados)**,
sintaxis JS comprobada con Node y AppTest con Streamlit 1.68.0 sin
excepciones en las 3 pantallas. No se probó todavía con un vídeo real
de más de 5 GB en el navegador: eso queda para probarlo en local con
un partido grande de verdad.

## Limpieza YOLO, hecha

La limpieza se hizo el 2026-12-11. En el repo solo queda el
Streamlit manual: `match.py`, `partido_html/index.html`,
`manual_events.py`, `manual_reports.py`,
`Plantillas preferente.xlsx`, los tests manuales y `partidos/`. No hay modelos, datasets ni tracking.
Todo lo de YOLO y análisis automático de vídeo queda exclusivo
en Game-view.
