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

En Windows, instala las dependencias de Python y ejecuta la app base
(`match.py`, no `prueba.py`, que es solo un prototipo):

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

Todo se marca en la pantalla única **Partido**, con el mismo registro
unificado, validado por `manual_events.py`. Arriba va el vídeo (ruta
local o subida de archivo, reproducido con `st.video()`), con su
tiempo MM:SS, botones de −5/−1/+1/+5 segundos, el minuto de saque en
el vídeo y el minuto de partido calculado (tiempo de vídeo − saque),
corregible a mano. Debajo, la botonera de los 14 tipos con equipo,
periodo, jugador de la alineación, zona Z1 a Z9 y nota opcional. La
sustitución y el pase piden un segundo jugador (el que entra y el
receptor).

El cronómetro en vivo sigue en la misma pantalla. Un selector,
**Fuente del minuto al marcar** (Vídeo por defecto, o Cronómetro en
vivo), dice de dónde sale el minuto de cada marcador: desde vídeo se
guardan el minuto de partido y el tiempo de vídeo; desde el
cronómetro se guarda su minuto y no se guarda tiempo de vídeo. La
lista cronológica de marcadores, al final de la pantalla, permite
«Ir a» el tiempo de vídeo de un marcador, editarlo (carga sus valores
y se guardan los cambios pulsando el botón del tipo), borrarlo y
deshacer el último.

`st.video()` no devuelve a Python el tiempo de reproducción, así que
el tiempo se escribe a mano en MM:SS: se pausa el vídeo en la jugada,
se lee el tiempo que muestra el reproductor y se anota. Esa
limitación se dice en la propia pantalla.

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
| `match.py` | Aplicación Streamlit manual (1.646 líneas) |
| `manual_events.py` | Marcadores: 14 tipos, validación, zonas Z1–Z9 |
| `manual_reports.py` | Exportación CSV/JSON/Excel/PDF y guardado en `partidos/` |
| `tests/test_manual_events.py` | 15 tests |
| `tests/test_manual_reports.py` | 18 tests |
| `Plantillas preferente.xlsx` | Plantillas de los 16 equipos de Preferente |
| `partidos/` | Partidos guardados, un JSON por partido |

Verificación de la pantalla única (2026-12-11, solo en local):
`compileall` sin errores, **33 tests, todos OK (2 saltados)** y
AppTest con Streamlit 1.68.0 sin excepciones en las 3 pantallas,
marcando desde vídeo y desde cronómetro, editando, borrando y
deshaciendo.

## Limpieza YOLO, pendiente

Los archivos de YOLO (módulos de vídeo, pesos, JSON de tracking y
docs de modelos) siguen en el repo, pero la versión manual ya no
los importa ni los carga. Su borrado se decide archivo por archivo
con la lista de `LIMPIEZA_YOLO.md` (unas 147 MB en total). Nada se
ha borrado todavía.
