import streamlit as st
import streamlit.components.v1 as components
import json
import io
import pandas as pd
from datetime import date
import shutil
import time
import os
import subprocess
from pathlib import Path
from html import escape as escape_html
from manual_events import (crear_marcador, resumen_partido, TIPOS,
                           normalizar_evento_componente, registrar_nonce)
import manual_reports


# matplotlib/numpy vienen con Streamlit; se importan con guarda para que
# la app no caiga si faltan (los mapas avisarían en ese caso).
try:
    import numpy as np
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    MPL_DISPONIBLE = True
except Exception:  # noqa: BLE001
    np = None
    plt = None
    MPL_DISPONIBLE = False

# mplsoccer dibuja el campo; si no está, se dibuja a mano con matplotlib.
try:
    from mplsoccer import Pitch
    MPLSOCER_DISPONIBLE = True
except Exception:  # noqa: BLE001
    Pitch = None
    MPLSOCER_DISPONIBLE = False

# VERSIÓN MANUAL (sin YOLO, decisión de Josenrique 2026-12-10): no hay
# análisis de vídeo, ni tracking, ni modelos. El vídeo solo se reproduce
# para marcar a mano (pantalla única "partido", vídeo + botonera);
# todo marcador lo pone un usuario
# y se valida con manual_events.py. Lo de YOLO queda solo en Game-view.

st.set_page_config(page_title="Match View - Regional Preferente Navarra", layout="wide")

# Pantalla Partido en HTML (partido_html/index.html, tema oscuro tipo
# Game-view): el vídeo se selecciona en el navegador y se reproduce con
# URL.createObjectURL, sin subirlo al servidor, así que soporta archivos
# de más de 5 GB sin cargarlos en memoria de Python. El componente es
# bidireccional: Python le pasa equipos/convocatorias/marcadores y el JS
# devuelve eventos con nonce que Python valida antes de guardar.
_PARTIDO_HTML_DIR = Path(__file__).resolve().parent / "partido_html" \
    if "__file__" in globals() else Path.cwd() / "partido_html"
_partido_html_component = components.declare_component(
    "partido_html", path=str(_PARTIDO_HTML_DIR))

# --- 1. CARGA DE PLANTILLAS DESDE EL EXCEL ---
@st.cache_data
def cargar_plantillas_excel():
    excel_path = "Plantillas preferente.xlsx"
    plantillas_por_equipo = {}
    
    if os.path.exists(excel_path):
        df = pd.read_excel(excel_path)
        # El excel tiene pares de columnas: Dorsal y Nombre por cada equipo
        for i in range(0, len(df.columns) - 1, 2):
            t_name = df.columns[i]
            if "Unnamed" in str(t_name):
                t_name = df.columns[i+1]
            
            c_dorsal = df.iloc[:, i]
            c_nombre = df.iloc[:, i+1]
            
            jugadores = []
            for d, n in zip(c_dorsal, c_nombre):
                if pd.notna(n):
                    # Limpiar espacios y formatear
                    d_clean = str(d).strip()
                    n_clean = str(n).strip()
                    try:
                        d_num = int(float(d_clean))
                    except:
                        d_num = 1
                    jugadores.append({"dorsal": d_num, "nombre": n_clean, "pos": "MED"})
            
            if jugadores:
                plantillas_por_equipo[str(t_name).strip()] = jugadores
                
    return plantillas_por_equipo

PLANTILLAS_EQUIPOS = cargar_plantillas_excel()
LISTA_EQUIPOS_NAVARRA = list(PLANTILLAS_EQUIPOS.keys()) if PLANTILLAS_EQUIPOS else [
    "C.D. San Miguel", "C.D. Aluvion", "C.A. Valtierrano", "C.D. San Adrian",
    "C.D. Mendi", "C.A. Milagres de Futbol", "C.D. Larrate", "C.D. Arenas",
    "C.D. River Ega", "C.D. Funes", "C.D. Azkarrena", "C.D. Ribaforada",
    "C.A. Cirbonero \"B\"", "C.D. Idoya", "C.D. Sesma", "C.D. Alesves"
]

POSICIONES = ["POR", "DEF", "MED", "DEL"]

# --- 2. INICIALIZACIÓN DE ESTADOS ---
if "authenticated" not in st.session_state:
    st.session_state.authenticated = False
if "pagina" not in st.session_state:
    st.session_state.pagina = "alineaciones"  # "alineaciones", "partido", "final"
if "eventos" not in st.session_state:
    st.session_state.eventos = []
if "zona_actual" not in st.session_state:
    st.session_state.zona_actual = "Z5 - Medio Centro"

def obtener_plantilla_inicial(eq_nombre):
    if eq_nombre in PLANTILLAS_EQUIPOS:
        completa = PLANTILLAS_EQUIPOS[eq_nombre].copy()
        # Tomar los primeros 11 como titulares y los 7 siguientes como suplentes
        xi = completa[:11] if len(completa) >= 11 else completa
        sup = completa[11:18] if len(completa) > 11 else []
        return xi, sup
    else:
        xi = [{"dorsal": i+1, "nombre": f"Jugador {i+1}", "pos": "POR" if i==0 else "MED"} for i in range(11)]
        sup = [{"dorsal": i+12, "nombre": f"Suplente {i+1}", "pos": "MED"} for i in range(7)]
        return xi, sup

eq_def_1 = LISTA_EQUIPOS_NAVARRA[0] if len(LISTA_EQUIPOS_NAVARRA) > 0 else "C.D. San Miguel"
eq_def_2 = LISTA_EQUIPOS_NAVARRA[1] if len(LISTA_EQUIPOS_NAVARRA) > 1 else "C.D. Aluvion"

xi_loc_init, sup_loc_init = obtener_plantilla_inicial(eq_def_1)
xi_vis_init, sup_vis_init = obtener_plantilla_inicial(eq_def_2)

if "datos_partido" not in st.session_state:
    st.session_state.datos_partido = {
        "temporada": "2026/2027",
        "competicion": "Regional Preferente Navarra",
        "fecha": date.today(),
        "descripcion": "Jornada 1",
        "eq_local": eq_def_1,
        "eq_visitante": eq_def_2,
        "color_local": "#1E88E5",
        "color_visitante": "#E53935",
        "form_local": "1-4-4-2",
        "form_visitante": "1-4-3-3",
        "xi_local": xi_loc_init,
        "sup_local": sup_loc_init,
        "xi_visitante": xi_vis_init,
        "sup_visitante": sup_vis_init
    }

# --- 3. PANTALLA DE ACCESO ---
# La llave NO está en el código (antes era "1234" fija y el mensaje de
# error la revelaba). Se lee de la variable de entorno
# MATCH_VIEW_PASSWORD o de los secrets de Streamlit
# (.streamlit/secrets.toml con access_password = "..."). Si no hay
# ninguna, se usa "1234" para no romper el acceso actual: cámbiala
# poniendo MATCH_VIEW_PASSWORD en tu PC antes de arrancar Streamlit.
import os as _os

def _llave_acceso():
    try:
        return st.secrets.get("access_password")
    except Exception:
        pass
    return _os.environ.get("MATCH_VIEW_PASSWORD") or "1234"

if not st.session_state.authenticated:
    st.subheader("🔒 Acceso al Panel de Análisis")
    # Con st.form, pulsar Enter en la contraseña envía el formulario
    # (sin form, Enter solo recargaba y había que pulsar "Entrar").
    with st.form("login"):
        pwd = st.text_input("Introduce la llave de acceso:", type="password")
        entrar = st.form_submit_button("Entrar", type="primary")
    if entrar:
        if pwd == _llave_acceso():
            st.session_state.authenticated = True
            st.rerun()
        else:
            st.error("Llave incorrecta")
    st.stop()

# --- Diseño visual: navegación única, componentes compactos ---
st.markdown("""
<style>
:root { color-scheme: dark; }
[data-testid="stAppViewContainer"] {
    background: #0B0E13;
    color: #E5EAF2;
}
[data-testid="stHeader"] { background: transparent; }
.block-container { max-width: 1560px; padding-top: 2.4rem; padding-bottom: 1rem; }
[data-testid="stMainBlockContainer"] h1,
[data-testid="stMainBlockContainer"] h2,
[data-testid="stMainBlockContainer"] h3 { letter-spacing: -.035em; }
[data-testid="stMainBlockContainer"] h4,
[data-testid="stMainBlockContainer"] h5 { color: #DAE4F3; }
[data-testid="stVerticalBlockBorderWrapper"] {
    border-radius: 13px;
}
div[data-testid="stMetric"] {
    background: #12161F; border: 1px solid #22304A;
    border-radius: 12px; padding: 12px 16px;
}
[data-testid="stMetricLabel"] { color: #AFC1D6; }
[data-testid="stMetricValue"] { color: #F3F7FC; font-weight: 700; }
div[data-testid="stDataFrame"], div[data-testid="stTable"] {
    border-radius: 10px; overflow: hidden;
}
div[data-testid="stExpander"] {
    background: #12161F; border: 1px solid #22304A;
    border-radius: 12px;
}
div.stButton > button { border-radius: 10px; font-weight: 600; }
div.stButton > button[kind="primary"] { background: #3D8BFF; border-color: #3D8BFF; }
div[data-testid="stAlert"] { border-radius: 10px; }
hr { border-color: #243145; }
.mv-head {
    display:flex; align-items:center; justify-content:space-between;
    flex-wrap:wrap; gap:12px; margin-bottom:10px; padding-right:190px;
}
.mv-logo { font-weight:800; letter-spacing:.11em; color:#F4F7FB; font-size:1.15rem; }
.mv-logo i { color:#4E92FF; font-style:normal; }
.mv-sub { color:#93A7C0; font-size:.81rem; margin-top:2px; }
.mv-match { color:#BCCCE0; font-size:.88rem; }
.mv-card { background:#12161F; border:1px solid #22304A; border-radius:16px;
  padding:20px 22px; margin-bottom:16px; }
.mv-card h3 { margin:0 0 14px; font-size:.95rem; letter-spacing:.09em;
  text-transform:uppercase; color:#EEF1F6; }
.mv-score { display:grid; grid-template-columns:1fr auto 1fr; align-items:center;
  text-align:center; gap:18px; }
.mv-team { font-size:1.65rem; font-weight:800; color:#EEF1F6; }
.mv-goals { color:#9DB1CC; margin-top:6px; font-size:.92rem; }
.mv-big { font-size:4.4rem; font-weight:900; line-height:1; color:#EEF1F6; }
.mv-big i { color:#3D8BFF; font-style:normal; }
.mv-meta { color:#9DB1CC; margin-top:8px; }
.mv-kpi { display:grid; grid-template-columns:52px 1fr 52px; align-items:center;
  gap:12px; font-weight:800; color:#EEF1F6; }
.mv-kpi .r { text-align:right; }
.mv-bar { height:11px; background:#1B2536; border-radius:99px; position:relative;
  overflow:hidden; }
.mv-bar b { position:absolute; top:0; bottom:0; }
.mv-bar .a { right:50%; background:#3D8BFF; border-radius:99px 0 0 99px; }
.mv-bar .b { left:50%; background:#EEF1F6; border-radius:0 99px 99px 0; }
.mv-lab { text-align:center; color:#9DB1CC; font-size:.84rem; margin:2px 0 10px; }
.mv-note { color:#9DB1CC; font-size:.88rem; line-height:1.5; }
.mv-stat { text-align:center; padding:8px 4px; }
.mv-stat b { display:block; font-size:2rem; color:#EEF1F6; }
.mv-stat span { color:#9DB1CC; font-size:.86rem; }
.mv-table { width:100%; border-collapse:collapse; color:#EEF1F6; }
.mv-table td,.mv-table th { padding:9px 6px; border-bottom:1px solid #22304A;
  text-align:left; }
.mv-table th { color:#9DB1CC; font-size:.78rem; text-transform:uppercase;
  letter-spacing:.06em; }
.mv-num { font-weight:900; color:#3D8BFF; }
.mv-section-title { margin:22px 0 10px; font-size:.95rem; letter-spacing:.09em;
  text-transform:uppercase; color:#EEF1F6; }

@media (max-width: 760px) {
  .block-container { padding-left:.8rem; padding-right:.8rem; }
  .mv-match { display:none; }
}
</style>
""", unsafe_allow_html=True)

if st.session_state.pagina == "video":
    # Pantalla Vídeo fusionada en Partido (2026-12-11): una sesión
    # heredada que apunte a la antigua pantalla de vídeo cae en la única.
    st.session_state.pagina = "partido"

_match_header = st.session_state.datos_partido
st.markdown(
    '<div class="mv-head"><div><div class="mv-logo">MATCH <i>VIEW</i></div>'
    '<div class="mv-sub">Herramienta manual · Regional Preferente</div></div>'
    '<div class="mv-match">'
    + escape_html(str(_match_header["eq_local"])) + ' &nbsp; vs &nbsp; '
    + escape_html(str(_match_header["eq_visitante"])) + '</div></div>',
    unsafe_allow_html=True,
)
_nav_options = [
    ("alineaciones", "Configurar"),
    ("partido", "Partido"),
    ("final", "Resultados"),
]
_nav_columns = st.columns(len(_nav_options), gap="small")
for _col, (_nav_page, _nav_label) in zip(_nav_columns, _nav_options):
    with _col:
        if st.button(
            _nav_label, key=f"mv_navigation_{_nav_page}",
            type="primary" if st.session_state.pagina == _nav_page else "secondary",
            use_container_width=True,
        ):
            if st.session_state.pagina != _nav_page:
                st.session_state.pagina = _nav_page
                st.rerun()

FORMACIONES_COORDS = {
    "1-4-4-2": [(8,50), (22,18), (22,38), (22,62), (22,82), (36,18), (36,38), (36,62), (36,82), (46,35), (46,65)],
    "1-4-3-3": [(8,50), (22,18), (22,38), (22,62), (22,82), (34,30), (32,50), (34,70), (45,20), (46,50), (45,80)],
    "1-4-2-3-1": [(8,50), (20,18), (20,38), (20,62), (20,82), (30,35), (30,65), (40,20), (40,50), (40,80), (47,50)],
    "1-3-5-2": [(8,50), (20,25), (20,50), (20,75), (34,15), (34,32), (32,50), (34,68), (34,85), (46,35), (46,65)],
    "1-5-3-2": [(8,50), (20,15), (20,32), (20,50), (20,68), (20,85), (34,30), (34,50), (34,70), (46,35), (46,65)]
}


def registrar_marcador(dp, tipo, minuto, periodo, equipo, zona=None,
                       jugador=None, jugador_2=None, detalle=None, nota="",
                       tiempo_video_s=None, reemplazar_id=None):
    """Valida un marcador con manual_events.crear_marcador y lo añade a
    st.session_state.eventos (o sustituye el de reemplazar_id, al editar
    desde la lista de la pantalla Partido). Devuelve (ok, mensaje). El dict guardado es el histórico
    de la app (Temporada/Competicion/Fecha/Descripcion/Periodo/Minuto/
    Equipo/Zona/Evento/Detalle/Jugador/Receptor) más Minuto_s,
    Tiempo_video_s, Nota y Origen, para que los datos descargados no cambien de formato.
    """
    equipos = [dp["eq_local"], dp["eq_visitante"]]
    convocatoria = {}
    for eq in equipos:
        if eq == dp["eq_local"]:
            xi, sup = dp["xi_local"], dp["sup_local"]
        else:
            xi, sup = dp["xi_visitante"], dp["sup_visitante"]
        convocatoria[eq] = [f"#{j['dorsal']} {j['nombre']}" for j in xi + sup]
    if reemplazar_id is None:
        nuevo_id = max([int(e.get("ID") or 0) for e in st.session_state.eventos],
                       default=0) + 1
    else:
        nuevo_id = int(reemplazar_id)
    try:
        marcador = crear_marcador(
            tipo, equipo, minuto, equipos, convocatoria, periodo=periodo,
            jugador=jugador, jugador_2=jugador_2, zona=zona, nota=nota,
            tiempo_video_s=tiempo_video_s, detalle=detalle, id=nuevo_id)
    except ValueError as err:
        return False, str(err)
    d = marcador.a_dict()
    evento = {
        "ID": d["ID"], "Temporada": dp["temporada"],
        "Competicion": dp["competicion"], "Fecha": str(dp["fecha"]),
        "Descripcion": dp["descripcion"], "Periodo": d["Periodo"],
        "Minuto": d["Minuto"], "Equipo": d["Equipo"], "Zona": d["Zona"],
        "Evento": d["Evento"], "Detalle": d["Detalle"],
        "Jugador": d["Jugador"], "Receptor": d["Receptor"],
        "Minuto_s": d["Minuto_s"], "Tiempo_video_s": d["Tiempo_video_s"],
        "Nota": d["Nota"], "Origen": d["Origen"],
    }
    if reemplazar_id is None:
        st.session_state.eventos.append(evento)
    else:
        for i, ev in enumerate(st.session_state.eventos):
            if int(ev.get("ID") or 0) == int(reemplazar_id):
                st.session_state.eventos[i] = evento
                break
        else:
            st.session_state.eventos.append(evento)
    return True, (f"Marcador registrado: {d['Evento']} / {d['Detalle']} "
                  f"({d['Minuto']}, {d['Equipo']})")


def _cargar_partido_guardado_ui():
    """Selector + botón para cargar un partido guardado en local.

    Se usa tanto con el partido vacío (pantalla final sin eventos) como
    con eventos. Al cargar, sustituye datos_partido, eventos y posesión
    estimada de la sesión y hace rerun a la pantalla final."""
    guardados = manual_reports.listar_partidos_guardados(Path("partidos"))
    opciones = ["— Elegir partido guardado —"] + [
        f"{g['fecha']} · {g['local']} vs {g['visitante']} · {g['jornada']} ({g['n_eventos']} marcadores)"
        for g in guardados]
    eleccion = st.selectbox("Cargar un partido guardado", opciones,
                            key="cargar_partido_select")
    if st.button("📂 Cargar partido", use_container_width=True,
                 key="cargar_partido_btn") and eleccion != opciones[0]:
        g = guardados[opciones.index(eleccion) - 1]
        try:
            datos = manual_reports.cargar_partido(Path(g["path"]))
            dp_cargado, ev_cargados, pos_cargada = manual_reports.partido_a_sesion(datos)
            st.session_state.datos_partido = dp_cargado
            st.session_state.eventos = ev_cargados
            st.session_state.posesion_estimada = pos_cargada
            st.session_state.pagina = "final"
            st.success(f"Partido cargado: {g['local']} vs {g['visitante']} ({g['fecha']}).")
            st.rerun()
        except (OSError, ValueError, KeyError) as err:
            st.error(f"No se pudo cargar el partido: {err}")


# --- 6b. AYUDAS GENÉRICAS: mapas manuales y clips ---
# Solo desde lo etiquetado a mano (zonas Z1-Z9, tiros, pases). Sin tracking.


def _mmss(segundos):
    segundos = max(0, int(segundos))
    return f"{segundos // 60:02d}:{segundos % 60:02d}"


def _mostrar_figura_streamlit(fig):
    """Render PNG pequeño y no mantener copias grandes de Matplotlib.
    Sin @st.cache_resource: una Figure no es hasheable (la pantalla de
    Resultados caía con eventos) y cachear impediría redibujar la
    figura nueva en cada rerun."""
    buffer = io.BytesIO()
    try:
        fig.savefig(buffer, format="png", dpi=80, bbox_inches="tight")
        st.image(buffer.getvalue(), use_container_width=True)
    finally:
        buffer.close()


def _dibujar_campo_mano(ax):
    """Campo 105x68 dibujado a mano con matplotlib (fallback sin
    mplsoccer): rectángulo, línea central, círculo, áreas y porterías."""
    import matplotlib.patches as mpatches
    ax.add_patch(mpatches.Rectangle((0, 0), 105, 68, fill=False, lw=1.5, ec="#9DB1CC"))
    ax.plot([52.5, 52.5], [0, 68], color="#9DB1CC", lw=1.5)
    ax.add_patch(mpatches.Circle((52.5, 34), 9.15, fill=False, lw=1.5, ec="#9DB1CC"))
    ax.plot([52.5], [34], marker="o", ms=3, color="#9DB1CC")
    for x0 in (0, 105):
        sgn = 1 if x0 == 0 else -1
        ax.add_patch(mpatches.Rectangle((min(x0, x0 + sgn * 16.5), 13.84), 16.5, 40.32,
                                        fill=False, lw=1.5, ec="#9DB1CC"))
        ax.add_patch(mpatches.Rectangle((min(x0, x0 + sgn * 5.5), 24.84), 5.5, 18.32,
                                        fill=False, lw=1.5, ec="#9DB1CC"))
        ax.plot([x0 + sgn * 11], [34], marker="o", ms=3, color="#9DB1CC")
        ax.add_patch(mpatches.Rectangle((min(x0, x0 - sgn * 2.44), 30.34), 2.44, 7.32,
                                        fill=False, lw=1.5, ec="#9DB1CC"))


# --- Visualizaciones del Menú Final (desde lo etiquetado a mano) ---
# Z1-Z9 es una rejilla 3x3 ABSOLUTA sobre el campo (105x68 m), tal como se
# muestra en la pantalla de partido: Z1-Z3 tercio izquierdo, Z4-Z6 central,
# Z7-Z9 derecho; dentro de cada tercio, Izq/Centro/Der es la banda (arriba /
# centro / abajo en el dibujo). No se registra la portería que ataca cada
# equipo en cada parte, así que las zonas se dibujan en términos absolutos,
# sin espejar por equipo. El punto marca el centro de la zona, nunca la
# posición exacta del evento: el etiquetado solo guarda la zona.

_ZONAS_ORDEN = ["Z1", "Z2", "Z3", "Z4", "Z5", "Z6", "Z7", "Z8", "Z9"]
# Centro de cada zona en metros (105x68): x por tercio, y por banda.
_ZONAS_CENTRO = {
    "Z1": (17.5, 56.67), "Z2": (17.5, 34.0), "Z3": (17.5, 11.33),
    "Z4": (52.5, 56.67), "Z5": (52.5, 34.0), "Z6": (52.5, 11.33),
    "Z7": (87.5, 56.67), "Z8": (87.5, 34.0), "Z9": (87.5, 11.33),
}
_ZONA_ANCHO = 35.0    # 105 / 3
_ZONA_ALTO = 68.0 / 3  # ~22.67
# Color de relleno del punto de tiro según el resultado (Detalle).
_TIRO_COLORES = {"Gol": "#FFB020", "A puerta": "#3D8BFF", "Fuera": "#EEF1F6"}


def _codigo_zona(valor):
    """Código Z1-Z9 de un valor de la columna Zona ('Z1 - Def. Izq' -> 'Z1';
    'Z1' -> 'Z1'). Devuelve None si no es una zona válida."""
    if valor is None:
        return None
    txt = str(valor).strip().upper()
    if len(txt) >= 2 and txt[0] == "Z" and txt[1] in "123456789":
        return txt[:2]
    return None


def _conteo_eventos_por_zona(df_eventos, equipo=None):
    """Conteo de eventos por zona Z1-Z9 (dict con las 9 zonas, aunque sea 0).
    Si se pasa equipo, solo cuenta sus eventos. Sin datos o sin columna Zona,
    devuelve todo a cero."""
    conteo = {z: 0 for z in _ZONAS_ORDEN}
    if df_eventos is None or len(df_eventos) == 0:
        return conteo
    if "Zona" not in df_eventos.columns:
        return conteo
    df = df_eventos
    if equipo is not None and "Equipo" in df.columns:
        df = df[df["Equipo"] == equipo]
    for valor in df["Zona"]:
        cod = _codigo_zona(valor)
        if cod is not None:
            conteo[cod] += 1
    return conteo


def _campo_en_ax(ax):
    """Dibuja el campo 105x68 en un ax ya creado (mplsoccer si está, si no
    el dibujo a mano de _dibujar_campo_mano)."""
    if MPLSOCER_DISPONIBLE:
        pitch = Pitch(pitch_type="custom", pitch_length=105, pitch_width=68,
                      pitch_color="#0E241A", line_color="#9DB1CC", linewidth=1.5)
        pitch.draw(ax=ax)
    else:
        ax.set_xlim(0, 105)
        ax.set_ylim(0, 68)
        ax.set_aspect("equal")
        _dibujar_campo_mano(ax)
    ax.set_xticks([])
    ax.set_yticks([])


def _estilo_figura(fig, axes):
    """Fondo oscuro de la app para que los mapas encajen en Resultados."""
    fig.patch.set_facecolor("#12161F")
    for ax in axes:
        ax.set_facecolor("#0E241A")


def generar_figura_mapa_tiros(df_eventos, eq_local, eq_visitante,
                              color_local="#1E88E5", color_visitante="#E53935"):
    """Figura matplotlib del mapa de tiros, desde los eventos Tiro etiquetados
    a mano. Cada tiro es un punto en el centro de su zona (Z1-Z9) con un
    pequeño desplazamiento determinista para que no se solapen los de la
    misma zona. Relleno por resultado (Detalle: Gol / A puerta / Fuera) y
    borde con el color del equipo que tira. Devuelve (fig, nota) o
    (None, motivo) si no hay tiros que dibujar."""
    if not MPL_DISPONIBLE:
        return None, "matplotlib no está disponible en este equipo."
    if df_eventos is None or len(df_eventos) == 0 or "Evento" not in df_eventos.columns:
        return None, "Sin eventos registrados en este partido."
    tiros = df_eventos[df_eventos["Evento"] == "Tiro"]
    if len(tiros) == 0:
        return None, "Sin tiros registrados en este partido."
    color_equipo = {eq_local: color_local, eq_visitante: color_visitante}
    rng = np.random.default_rng(7)  # mismo dibujo en cada ejecución
    xs, ys, caras, bordes = [], [], [], []
    n_dibujados = 0
    for _, ev in tiros.iterrows():
        cod = _codigo_zona(ev.get("Zona"))
        if cod is None:
            continue
        cx, cy = _ZONAS_CENTRO[cod]
        x = float(np.clip(cx + rng.uniform(-7, 7),
                          cx - _ZONA_ANCHO / 2 + 2, cx + _ZONA_ANCHO / 2 - 2))
        y = float(np.clip(cy + rng.uniform(-5, 5),
                          cy - _ZONA_ALTO / 2 + 2, cy + _ZONA_ALTO / 2 - 2))
        xs.append(x)
        ys.append(y)
        caras.append(_TIRO_COLORES.get(str(ev.get("Detalle", "")).strip(), "#9E9E9E"))
        bordes.append(color_equipo.get(ev.get("Equipo"), "#9DB1CC"))
        n_dibujados += 1
    if n_dibujados == 0:
        return None, "Los tiros registrados no tienen una zona Z1-Z9 válida."
    fig, ax = plt.subplots(figsize=(10, 6.8))
    _campo_en_ax(ax)
    ax.scatter(xs, ys, s=170, c=caras, edgecolors=bordes, linewidths=2.0, zorder=5)
    from matplotlib.lines import Line2D
    leyenda = [
        Line2D([0], [0], marker="o", color="w", markerfacecolor=c, markeredgecolor="#9DB1CC",
               markersize=11, label=f"{det} ({sum(1 for f in caras if f == c)})")
        for det, c in _TIRO_COLORES.items() if c in caras
    ]
    leyenda += [
        Line2D([0], [0], marker="o", color="w", markerfacecolor="#12161F",
               markeredgecolor=color_local, markeredgewidth=2.0, markersize=11,
               label=f"Borde: {eq_local}"),
        Line2D([0], [0], marker="o", color="w", markerfacecolor="#12161F",
               markeredgecolor=color_visitante, markeredgewidth=2.0, markersize=11,
               label=f"Borde: {eq_visitante}"),
    ]
    ax.legend(handles=leyenda, loc="upper center", bbox_to_anchor=(0.5, -0.02),
              ncol=3, frameon=False, fontsize=10, labelcolor="#EEF1F6")
    ax.set_title(f"Mapa de tiros — {eq_local} vs {eq_visitante} "
                 f"({n_dibujados} tiros)", fontsize=13, color="#EEF1F6")
    _estilo_figura(fig, [ax])
    fig.tight_layout()
    nota = ("Cada punto es un tiro etiquetado a mano, situado en el centro de "
            "su zona (Z1–Z3 tercio izquierdo, Z7–Z9 derecho): no es la posición "
            "exacta del tiro. Relleno por resultado, borde por equipo.")
    return fig, nota


def generar_figura_mapa_zonas(df_eventos, eq_local, eq_visitante,
                              color_local="#1E88E5", color_visitante="#E53935"):
    """Figura matplotlib de actividad por zonas: dos campos lado a lado
    (local / visitante) con la densidad de eventos por zona Z1-Z9. Cada celda
    se colorea con el color del equipo (más intenso = más eventos) y lleva el
    conteo. La escala de intensidad es común a ambos equipos (el máximo de
    los dos), para que se puedan comparar. Devuelve (fig, nota) o
    (None, motivo) si no hay eventos con zona válida."""
    if not MPL_DISPONIBLE:
        return None, "matplotlib no está disponible en este equipo."
    if df_eventos is None or len(df_eventos) == 0 or "Zona" not in df_eventos.columns:
        return None, "Sin eventos registrados en este partido."
    c_local = _conteo_eventos_por_zona(df_eventos, eq_local)
    c_vis = _conteo_eventos_por_zona(df_eventos, eq_visitante)
    total = sum(c_local.values()) + sum(c_vis.values())
    if total == 0:
        return None, "Los eventos registrados no tienen una zona Z1-Z9 válida."
    vmax = max(max(c_local.values()), max(c_vis.values()))
    import matplotlib.patches as mpatches
    fig, axes = plt.subplots(1, 2, figsize=(11, 6.2))
    for ax, equipo, conteo, color in (
            (axes[0], eq_local, c_local, color_local),
            (axes[1], eq_visitante, c_vis, color_visitante)):
        _campo_en_ax(ax)
        for z in _ZONAS_ORDEN:
            cx, cy = _ZONAS_CENTRO[z]
            n = conteo[z]
            ax.add_patch(mpatches.Rectangle(
                (cx - _ZONA_ANCHO / 2, cy - _ZONA_ALTO / 2),
                _ZONA_ANCHO, _ZONA_ALTO,
                facecolor=color, alpha=(0.85 * n / vmax) if n > 0 else 0.0,
                edgecolor="#9DB1CC", lw=0.8, zorder=2))
            ax.text(cx - _ZONA_ANCHO / 2 + 1.5, cy + _ZONA_ALTO / 2 - 3.5, z,
                    fontsize=8, color="#9DB1CC", ha="left", va="top", zorder=4)
            ax.text(cx, cy, str(n), fontsize=14, fontweight="bold",
                    color="#FFFFFF" if n > 0 else "#5B6B82",
                    ha="center", va="center", zorder=4)
        ax.set_title(f"{equipo} ({sum(conteo.values())} eventos)", fontsize=12, color="#EEF1F6")
    fig.suptitle("Actividad por zonas — eventos etiquetados a mano", fontsize=13, color="#EEF1F6")
    _estilo_figura(fig, axes)
    fig.tight_layout(rect=[0, 0, 1, 0.94])
    nota = (f"Eventos por zona Z1–Z9 (Z1–Z3 tercio izquierdo, Z7–Z9 derecho). "
            f"Intensidad común a ambos equipos: el máximo es {vmax} eventos "
            f"en una zona. Reutiliza los conteos por zona de arriba.")
    return fig, nota


def _posicion_jugador_formacion(dp, equipo, etiqueta):
    """(x, y) en metros (campo 105x68) para un jugador de la alineación:
    la posición de su puesto en la formación del equipo (espejada para el
    visitante, como la vista previa táctica). Los suplentes no tienen
    puesto en la formación: van al centro de su línea (media de los
    titulares de su misma posición). La etiqueta es "#dorsal Nombre"."""
    local = equipo == dp["eq_local"]
    xi = dp["xi_local"] if local else dp["xi_visitante"]
    sup = dp["sup_local"] if local else dp["sup_visitante"]
    form = dp.get("form_local" if local else "form_visitante", "1-4-4-2")
    coords = FORMACIONES_COORDS.get(form) or FORMACIONES_COORDS["1-4-4-2"]
    idx = None
    pos = "MED"
    for i, j in enumerate(xi):
        if f"#{j['dorsal']} {j['nombre']}" == etiqueta:
            idx = i
            pos = j.get("pos", "MED")
            break
    if idx is None:
        for j in sup:
            if f"#{j['dorsal']} {j['nombre']}" == etiqueta:
                pos = j.get("pos", "MED")
                break
    if idx is not None and idx < len(coords):
        x_pct, y_pct = coords[idx]
    else:
        xs = [coords[i][0] for i, j in enumerate(xi)
              if j.get("pos") == pos and i < len(coords)]
        ys = [coords[i][1] for i, j in enumerate(xi)
              if j.get("pos") == pos and i < len(coords)]
        if xs:
            x_pct, y_pct = sum(xs) / len(xs), sum(ys) / len(ys)
        else:
            x_pct = {"POR": 8, "DEF": 22, "MED": 35, "DEL": 46}.get(pos, 35)
            y_pct = 50
    if not local:
        x_pct = 100 - x_pct
    return x_pct / 100 * 105, (100 - y_pct) / 100 * 68


def generar_figura_red_pases(df_eventos, dp):
    """Red de pases por equipo (dos campos lado a lado): nodos = jugadores
    en su posición de formación, líneas con grosor por nº de pases
    completados entre cada pareja. Solo usa pases registrados en vivo con
    pasador y receptor (acción "Pase", Detalle "Completado"); los fallidos
    no entran en la red. Devuelve (fig, nota) o (None, motivo) si no hay
    pases que dibujar."""
    if not MPL_DISPONIBLE:
        return None, "matplotlib no está disponible en este equipo."
    if df_eventos is None or len(df_eventos) == 0 or "Evento" not in df_eventos.columns:
        return None, "Sin eventos registrados en este partido."
    if "Jugador" not in df_eventos.columns or "Receptor" not in df_eventos.columns:
        return None, ("Los eventos de este partido no tienen pasador ni "
                      "receptor: se registraron antes de añadir la acción "
                      "\"Pase\".")
    pases = df_eventos[(df_eventos["Evento"] == "Pase")
                       & (df_eventos["Detalle"] == "Completado")]
    if len(pases) == 0:
        return None, "Sin pases completados con pasador y receptor en este partido."
    eq_local, eq_visitante = dp["eq_local"], dp["eq_visitante"]
    color_equipo = {eq_local: "#3D8BFF", eq_visitante: "#EEF1F6"}
    fig, axes = plt.subplots(1, 2, figsize=(11, 6.2))
    alguna = False
    for ax, equipo in ((axes[0], eq_local), (axes[1], eq_visitante)):
        _campo_en_ax(ax)
        sub = pases[pases["Equipo"] == equipo] if "Equipo" in pases.columns else pases.iloc[0:0]
        pares = {}
        implicados = {}
        for _, ev in sub.iterrows():
            a = str(ev.get("Jugador", "") or "").strip()
            b = str(ev.get("Receptor", "") or "").strip()
            if not a or not b or a == b:
                continue
            pares[(a, b)] = pares.get((a, b), 0) + 1
            implicados[a] = implicados.get(a, 0) + 1
            implicados[b] = implicados.get(b, 0) + 1
        n_pases = sum(pares.values())
        if not pares:
            ax.text(52.5, 34, "Sin pases\ncompletados", ha="center", va="center",
                    fontsize=11, color="#9DB1CC")
            ax.set_title(f"{equipo} (0 pases)", fontsize=12, color="#EEF1F6")
            continue
        alguna = True
        max_n = max(pares.values())
        for (a, b), n in sorted(pares.items(), key=lambda kv: kv[1]):
            xa, ya = _posicion_jugador_formacion(dp, equipo, a)
            xb, yb = _posicion_jugador_formacion(dp, equipo, b)
            ax.plot([xa, xb], [ya, yb], color=color_equipo[equipo],
                    lw=0.8 + 3.0 * (n / max_n), alpha=0.75, zorder=3,
                    solid_capstyle="round")
            ax.text((xa + xb) / 2, (ya + yb) / 2 + 2.2, str(n), fontsize=9,
                    fontweight="bold", color="#9DB1CC", ha="center",
                    va="bottom", zorder=4)
        for etiqueta, total in implicados.items():
            x, y = _posicion_jugador_formacion(dp, equipo, etiqueta)
            ax.scatter([x], [y], s=180 + 90 * min(total, 12),
                       c=color_equipo[equipo], edgecolors="#EEF1F6",
                       linewidths=1.5, zorder=5)
            # Etiqueta corta (dorsal + primer nombre) para que no se
            # solapen las de jugadores cercanos en la misma línea.
            _partes = etiqueta.split(" ", 1)
            _corto = _partes[0] + (" " + _partes[1].split()[0]
                                   if len(_partes) > 1 else "")
            ax.text(x, y - 4.5, _corto, fontsize=8, ha="center",
                    va="top", zorder=6, color="#EEF1F6")
        ax.set_title(f"{equipo} ({n_pases} pases)", fontsize=12, color="#EEF1F6")
    if not alguna:
        plt.close(fig)
        return None, "Sin pases completados con pasador y receptor en este partido."
    fig.suptitle("Red de pases — solo pases completados, registrados en vivo",
                 fontsize=13, color="#EEF1F6")
    _estilo_figura(fig, axes)
    fig.tight_layout(rect=[0, 0, 1, 0.94])
    nota = ("Nodos en la posición de su formación (suplentes: centro de su "
            "línea); el tamaño es el nº de pases en los que participa el "
            "jugador y el grosor, los pases entre cada pareja. La zona del "
            "receptor no se registra: la red no indica dónde se recibió "
            "cada pase.")
    return fig, nota


def cortar_clip_ffmpeg(ruta_video, inicio_s, fin_s, salida):
    """Corte en bruto con ffmpeg (sin overlay). Devuelve True si va bien."""
    if shutil.which("ffmpeg") is None:
        return False
    cmd = ["ffmpeg", "-y", "-ss", str(inicio_s), "-to", str(fin_s),
           "-i", str(ruta_video), "-c", "copy", str(salida)]
    res = subprocess.run(cmd, capture_output=True, text=True)
    return res.returncode == 0 and Path(salida).is_file()


# --- 4. PANTALLA 1: MENÚ PRINCIPAL (ALINEACIONES Y CONFIGURACIÓN) ---
if st.session_state.pagina == "alineaciones":
    dp = st.session_state.datos_partido
    
    top_izq, top_der = st.columns([4, 1])
    with top_izq:
        st.markdown("##### 📋 Datos del Encuentro")
        c1, c2, c3, c4 = st.columns(4)
        dp["temporada"] = c1.text_input("Temporada", dp["temporada"])
        dp["competicion"] = c2.text_input("Competición", dp["competicion"])
        dp["fecha"] = c3.date_input("Fecha", dp["fecha"])
        
        # Selector de Jornada 1 a 30
        jornadas_opciones = [f"Jornada {i}" for i in range(1, 31)]
        if dp["descripcion"] not in jornadas_opciones:
            dp["descripcion"] = jornadas_opciones[0]
        dp["descripcion"] = c4.selectbox("Jornada", jornadas_opciones, index=jornadas_opciones.index(dp["descripcion"]))
        
    with top_der:
        st.write("")
        st.write("")
        if st.button("Siguiente ➡️", type="primary", use_container_width=True):
            st.session_state.pagina = "partido"
            st.rerun()

    st.divider()

    # Configuración de Equipos
    inf_izq, inf_der = st.columns(2)
    lista_formaciones = list(FORMACIONES_COORDS.keys())
    
    with inf_izq:
        st.markdown("##### ⚙️ Configuración Equipo Local")
        b1, b2, b3 = st.columns([2, 1, 2])
        nuevo_local = b1.selectbox("Equipo Local", LISTA_EQUIPOS_NAVARRA, index=LISTA_EQUIPOS_NAVARRA.index(dp["eq_local"]) if dp["eq_local"] in LISTA_EQUIPOS_NAVARRA else 0)
        if nuevo_local != dp["eq_local"]:
            dp["eq_local"] = nuevo_local
            dp["xi_local"], dp["sup_local"] = obtener_plantilla_inicial(nuevo_local)
            st.rerun()
            
        dp["color_local"] = b2.color_picker("Color Local", dp["color_local"])
        dp["form_local"] = b3.selectbox("Táctica Local", lista_formaciones, index=lista_formaciones.index(dp["form_local"]) if dp["form_local"] in lista_formaciones else 0)

    with inf_der:
        st.markdown("##### ⚙️ Configuración Equipo Visitante")
        b4, b5, b6 = st.columns([2, 1, 2])
        nuevo_vis = b4.selectbox("Equipo Visitante", LISTA_EQUIPOS_NAVARRA, index=LISTA_EQUIPOS_NAVARRA.index(dp["eq_visitante"]) if dp["eq_visitante"] in LISTA_EQUIPOS_NAVARRA else 1)
        if nuevo_vis != dp["eq_visitante"]:
            dp["eq_visitante"] = nuevo_vis
            dp["xi_visitante"], dp["sup_visitante"] = obtener_plantilla_inicial(nuevo_vis)
            st.rerun()
            
        dp["color_visitante"] = b5.color_picker("Color Visitante", dp["color_visitante"])
        dp["form_visitante"] = b6.selectbox("Táctica Visitante", lista_formaciones, index=lista_formaciones.index(dp["form_visitante"]) if dp["form_visitante"] in lista_formaciones else 1)


    st.divider()

    # Configuración de Jugadores (Titulares y 7 Suplentes con selector de jugador del Excel y posición)
    col_jug_local, col_campo_central, col_jug_visitante = st.columns([1.5, 3, 1.5])

    def renderizar_convocatoria(eq_nombre, xi_list, sup_list, prefix):
        st.markdown(f"**Convocatoria: {eq_nombre}**")
        
        # Obtener nombres disponibles en la plantilla de ese equipo para el selectbox
        nombres_disponibles = [j["nombre"] for j in PLANTILLAS_EQUIPOS.get(eq_nombre, [])]
        if not nombres_disponibles:
            nombres_disponibles = [f"Jugador {i}" for i in range(1, 25)]

        st.caption("XI Inicial (Titulares)")
        for idx, jugador in enumerate(xi_list):
            c_d, c_n, c_p = st.columns([1, 2.8, 1.4])
            jugador["dorsal"] = c_d.number_input("D", value=int(jugador.get("dorsal", idx+1)), key=f"{prefix}_xi_d_{idx}", label_visibility="collapsed")
            
            # Selector de nombre basado en la plantilla del CSV/Excel
            current_name = jugador.get("nombre", nombres_disponibles[0])
            if current_name not in nombres_disponibles:
                nombres_disponibles.append(current_name)
            jugador["nombre"] = c_n.selectbox("Nom", nombres_disponibles, index=nombres_disponibles.index(current_name), key=f"{prefix}_xi_n_{idx}", label_visibility="collapsed")
            
            # Selector de Posición
            current_pos = jugador.get("pos", "MED")
            jugador["pos"] = c_p.selectbox("Pos", POSICIONES, index=POSICIONES.index(current_pos) if current_pos in POSICIONES else 0, key=f"{prefix}_xi_p_{idx}", label_visibility="collapsed")
        
        st.caption("Banquillo (7 Suplentes)")
        for idx, jugador in enumerate(sup_list):
            c_d, c_n, c_p = st.columns([1, 2.8, 1.4])
            jugador["dorsal"] = c_d.number_input("D", value=int(jugador.get("dorsal", idx+12)), key=f"{prefix}_sup_d_{idx}", label_visibility="collapsed")
            
            current_name = jugador.get("nombre", nombres_disponibles[min(idx+11, len(nombres_disponibles)-1)])
            if current_name not in nombres_disponibles:
                nombres_disponibles.append(current_name)
            jugador["nombre"] = c_n.selectbox("Nom", nombres_disponibles, index=nombres_disponibles.index(current_name), key=f"{prefix}_sup_n_{idx}", label_visibility="collapsed")
            
            current_pos = jugador.get("pos", "MED")
            jugador["pos"] = c_p.selectbox("Pos", POSICIONES, index=POSICIONES.index(current_pos) if current_pos in POSICIONES else 0, key=f"{prefix}_sup_p_{idx}", label_visibility="collapsed")

    with col_jug_local:
        renderizar_convocatoria(dp["eq_local"], dp["xi_local"], dp["sup_local"], "l")

    with col_campo_central:
        st.markdown("##### 🏟️ Vista Previa Táctica del XI Inicial")
        fichas_html = ""
        for i, (x, y) in enumerate(FORMACIONES_COORDS[dp["form_local"]], 1):
            fichas_html += f'<div style="position:absolute; left:{x}%; top:{y}%; transform:translate(-50%,-50%); width:24px; height:24px; background:{dp["color_local"]}; color:white; border:2px solid white; border-radius:50%; text-align:center; line-height:20px; font-size:11px; font-weight:bold;">{i}</div>'
        for i, (x, y) in enumerate(FORMACIONES_COORDS[dp["form_visitante"]], 1):
            fichas_html += f'<div style="position:absolute; left:{100-x}%; top:{y}%; transform:translate(-50%,-50%); width:24px; height:24px; background:{dp["color_visitante"]}; color:white; border:2px solid white; border-radius:50%; text-align:center; line-height:20px; font-size:11px; font-weight:bold;">{i}</div>'

        st.markdown(f"""
        <div style="position:relative; width:100%; height:420px; background-color:#2e7d32; border:3px solid white; border-radius:8px; overflow:hidden;">
            <div style="position:absolute; left:50%; top:0; bottom:0; width:2px; background:rgba(255,255,255,0.8);"></div>
            <div style="position:absolute; left:50%; top:50%; transform:translate(-50%,-50%); width:70px; height:70px; border:2px solid rgba(255,255,255,0.8); border-radius:50%;"></div>
            <div style="position:absolute; left:15px; top:8px; color:white; font-weight:bold; font-size:13px;">{dp["eq_local"]}</div>
            <div style="position:absolute; right:15px; top:8px; color:white; font-weight:bold; font-size:13px;">{dp["eq_visitante"]}</div>
            {fichas_html}
        </div>
        """, unsafe_allow_html=True)

    with col_jug_visitante:
        renderizar_convocatoria(dp["eq_visitante"], dp["xi_visitante"], dp["sup_visitante"], "v")


# --- 5. PANTALLA 2: PARTIDO (HTML: vídeo local + botonera) ---
# Pantalla única Partido+Vídeo en HTML (decisión de Josenrique,
# 2026-12-11), con el aspecto oscuro de Game-view como referencia. El
# vídeo se selecciona en el navegador (input file + URL.createObjectURL)
# y se reproduce en streaming desde disco, sin subirlo al servidor
# Streamlit ni cargarlo en memoria de Python: por eso soporta archivos
# de más de 5 GB. Es la única vía de vídeo (la antigua ruta local con
# servidor de rangos se retiró el 2026-12-11): si se cambia de pantalla
# hay que volver a seleccionar el archivo. Cabina tipo análisis en el
# HTML: vídeo en el centro, botonera agrupada a la derecha, registro a
# la izquierda y línea de tiempo abajo, todo visible sin scroll en
# escritorio. El cronómetro en vivo y el selector de fuente del minuto
# (Vídeo/Cronómetro) viven dentro del HTML; con fuente cronómetro el
# marcador guarda su minuto y no el tiempo de vídeo. Un solo registro
# unificado: todo evento se normaliza con
# manual_events.normalizar_evento_componente y se valida con
# registrar_marcador antes de guardarse; nada se guarda solo desde JS.
# Sin YOLO: nada se detecta solo.
elif st.session_state.pagina == "partido":
    dp = st.session_state.datos_partido
    equipos_partido = [dp["eq_local"], dp["eq_visitante"]]
    if "video_saque_s" not in st.session_state:
        st.session_state.video_saque_s = 0
    if "partido_equipo" not in st.session_state:
        _eq_previo = st.session_state.get("equipo")
        st.session_state.partido_equipo = (
            _eq_previo if _eq_previo in equipos_partido else dp["eq_local"])
    if st.session_state.partido_equipo not in equipos_partido:
        st.session_state.partido_equipo = dp["eq_local"]
    if "partido_periodo" not in st.session_state:
        _per_previo = st.session_state.get("periodo")
        st.session_state.partido_periodo = (
            _per_previo if _per_previo in ("1ª Parte", "2ª Parte")
            else "1ª Parte")
    if "partido_nonces" not in st.session_state:
        st.session_state.partido_nonces = []

    def _convocatoria(equipo):
        if equipo == dp["eq_local"]:
            xi, sup = dp["xi_local"], dp["sup_local"]
        else:
            xi, sup = dp["xi_visitante"], dp["sup_visitante"]
        xi_txt = [f"#{j['dorsal']} {j['nombre']}" for j in xi]
        sup_txt = [f"#{j['dorsal']} {j['nombre']}" for j in sup]
        return xi_txt, sup_txt

    def _orden_minuto(ev):
        """Segundos para ordenar la lista: Minuto_s si existe, si no el Minuto."""
        _s = ev.get("Minuto_s")
        if _s is not None:
            try:
                return int(_s)
            except (TypeError, ValueError):
                pass
        try:
            from manual_events import mmss_a_segundos as _a_s
            return _a_s(str(ev.get("Minuto") or "00:00"))
        except ValueError:
            return 0

    def _tipo_de_evento(ev):
        for _tipo, (_evento, _detalle) in TIPOS.items():
            if ev.get("Evento") == _evento and ev.get("Detalle") == _detalle:
                return _tipo
        if ev.get("Evento") == "Pase":
            return "pase"
        return None

    _flash = st.session_state.pop("_flash_partido", None)
    if _flash:
        _tipo_flash, _msg_flash = _flash
        if _tipo_flash == "warning":
            st.warning(_msg_flash)
        else:
            st.success(_msg_flash)

    # Sin cabecera Streamlit en esta pantalla: la navegación superior
    # (Configurar/Partido/Resultados) ya lleva a cada sitio —«Finalizar
    # Partido» duplicaba Resultados y también se retiró— y todo lo demás
    # (vídeo, cronómetro, fuente del minuto, botonera) vive en el HTML.

    _convocatorias = {}
    for _eq in equipos_partido:
        _xi_txt, _sup_txt = _convocatoria(_eq)
        _convocatorias[_eq] = {"xi": _xi_txt, "suplentes": _sup_txt}
    _marcadores_html = []
    for _ev in sorted(st.session_state.eventos, key=_orden_minuto):
        _tvid = _ev.get("Tiempo_video_s")
        _marcadores_html.append({
            "id": int(_ev.get("ID") or 0),
            "tipo": _tipo_de_evento(_ev),
            "minuto": _ev.get("Minuto", ""),
            "tiempo_video_s": int(_tvid) if isinstance(
                _tvid, (int, float)) else None,
            "equipo": _ev.get("Equipo", ""),
            "periodo": _ev.get("Periodo", "1ª Parte"),
            "evento": _ev.get("Evento", ""),
            "detalle": _ev.get("Detalle", ""),
            "jugador": _ev.get("Jugador"),
            "receptor": _ev.get("Receptor"),
            "zona": _ev.get("Zona"),
            "nota": _ev.get("Nota") or "",
        })

    _valor_componente = _partido_html_component(
        equipos=equipos_partido,
        convocatorias=_convocatorias,
        zonas=[
            "Z1 - Def. Izq", "Z4 - Medio Izq", "Z7 - Ataque Izq",
            "Z2 - Def. Centro", "Z5 - Medio Centro", "Z8 - Ataque Centro",
            "Z3 - Def. Der", "Z6 - Medio Der", "Z9 - Ataque Der",
        ],
        equipo=st.session_state.partido_equipo,
        periodo=st.session_state.partido_periodo,
        zona=st.session_state.zona_actual,
        saque_s=int(st.session_state.video_saque_s or 0),
        marcadores=_marcadores_html,
        key="partido_html",
        default=None,
        height=872,
    )

    # Procesar el evento del componente una sola vez (nonce): el valor
    # persiste entre reruns y sin esto cada rerun duplicaría el marcador.
    if isinstance(_valor_componente, dict) and _valor_componente:
        _nonce = _valor_componente.get("nonce")
        _es_nuevo = True
        if isinstance(_nonce, str) and _nonce.strip():
            _es_nuevo = registrar_nonce(
                _nonce.strip(), st.session_state.partido_nonces)
        if _es_nuevo:
            try:
                _evento = normalizar_evento_componente(_valor_componente)
            except ValueError as err:
                st.session_state["_flash_partido"] = (
                    "warning", f"Marcador no válido: {err}")
                st.rerun()
            if _evento["accion"] == "marcar":
                # El minuto y el tiempo de vídeo ya vienen resueltos
                # del HTML según la fuente elegida allí (con cronómetro,
                # tiempo_video_s llega a None y se fuerza en la
                # normalización).
                _minuto = _evento["minuto"]
                _tiempo_video_s = _evento["tiempo_video_s"]
                _ok, _mensaje = registrar_marcador(
                    dp, _evento["tipo"], minuto=_minuto,
                    periodo=_evento["periodo"], equipo=_evento["equipo"],
                    zona=_evento["zona"], jugador=_evento["jugador"],
                    jugador_2=_evento["jugador_2"],
                    detalle=_evento["detalle"], nota=_evento["nota"],
                    tiempo_video_s=_tiempo_video_s,
                    reemplazar_id=_evento["reemplazar_id"])
                if _ok:
                    if _evento["reemplazar_id"] is not None:
                        _mensaje = (f"Cambios guardados "
                                    f"(ID {_evento['reemplazar_id']}): "
                                    + _mensaje)
                    st.session_state.partido_equipo = _evento["equipo"]
                    st.session_state.equipo = _evento["equipo"]
                    st.session_state.partido_periodo = _evento["periodo"]
                    st.session_state.periodo = _evento["periodo"]
                    if _evento["zona"]:
                        st.session_state.zona_actual = _evento["zona"]
                    if _evento["saque_s"] is not None:
                        st.session_state.video_saque_s = _evento["saque_s"]
                    st.session_state["_flash_partido"] = ("success", _mensaje)
                else:
                    st.session_state["_flash_partido"] = ("warning", _mensaje)
                st.rerun()
            elif _evento["accion"] == "borrar":
                _antes = len(st.session_state.eventos)
                st.session_state.eventos = [
                    e for e in st.session_state.eventos
                    if int(e.get("ID") or 0) != _evento["id"]]
                if len(st.session_state.eventos) < _antes:
                    st.session_state["_flash_partido"] = (
                        "success", f"Marcador borrado (ID {_evento['id']}).")
                st.rerun()
            elif _evento["accion"] == "deshacer":
                if st.session_state.eventos:
                    _ultimo = st.session_state.eventos.pop()
                    st.session_state["_flash_partido"] = (
                        "success",
                        f"Deshecho el último marcador "
                        f"({_ultimo.get('Minuto', '')}, "
                        f"{_ultimo.get('Evento', '')} / "
                        f"{_ultimo.get('Detalle', '')}).")
                st.rerun()


# --- 6. PANTALLA 3: MENÚ FINAL / POST-PARTIDO ---
elif st.session_state.pagina == "final":
    dp = st.session_state.datos_partido
    _eq_local, _eq_visitante = dp["eq_local"], dp["eq_visitante"]

    col_b1, col_b2 = st.columns([1, 4])
    with col_b1:
        if st.button("⬅️ Volver al Partido", use_container_width=True):
            st.session_state.pagina = "partido"
            st.rerun()
    with col_b2:
        st.markdown("### Resultados del partido")

    if not st.session_state.eventos:
        st.markdown(
            '<div class="mv-card"><h3>Todavía no hay marcadores</h3>'
            '<p class="mv-note">Marca las acciones en la pantalla Partido '
            'o abre un partido guardado para ver aquí su informe.</p></div>',
            unsafe_allow_html=True)
        if manual_reports.listar_partidos_guardados(Path("partidos")):
            st.markdown("#### Abrir un partido guardado")
            _cargar_partido_guardado_ui()
    else:
        # Contenedores en el orden visual de la pantalla. La tabla
        # editable va plegada al final, pero se rellena primero en el
        # código para que cualquier corrección actualice el informe.
        _cont_hero = st.container()
        _cont_principal = st.container()
        _cont_detalle = st.container()
        _cont_mapas = st.container()
        _cont_jugadores = st.container()
        _cont_clips = st.container()
        _cont_descargas = st.container()
        _cont_ajustes = st.container()
        _cont_editor = st.expander(
            "Ver y corregir todos los marcadores", expanded=False)

        _df_base = pd.DataFrame(st.session_state.eventos)
        for _col in ("Zona", "Jugador", "Receptor", "Nota", "Detalle"):
            if _col in _df_base.columns:
                _df_base[_col] = _df_base[_col].fillna("")
        with _cont_editor:
            st.caption(
                "Solo para corregir. Al cambiar una celda, el informe de "
                "arriba se actualiza.")
            _columnas_ocultas = {
                _col: None for _col in (
                    "ID", "Temporada", "Competicion", "Fecha", "Descripcion",
                    "Minuto_s", "Tiempo_video_s", "Origen")
                if _col in _df_base.columns}
            df_editado = st.data_editor(
                _df_base, num_rows="dynamic", use_container_width=True,
                key="editor_marcadores_final",
                column_config=_columnas_ocultas)
        _eventos = df_editado.to_dict("records")
        _analitica = manual_reports.analitica_partido(
            _eventos, dp, st.session_state.get("posesion_estimada"))
        _marcador = _analitica["marcador"]

        def _goles_html(eq):
            goles = _analitica["goles"][eq]
            if not goles:
                return "Sin goles registrados"
            return " · ".join(
                escape_html(f"⚽ {g['minuto']} {g['jugador']}".strip())
                for g in goles)

        _fecha = dp.get("fecha")
        _fecha_txt = (_fecha.strftime("%d/%m/%Y")
                      if hasattr(_fecha, "strftime") else str(_fecha or ""))
        with _cont_hero:
            st.markdown(
                '<div class="mv-card"><div class="mv-score">'
                f'<div><div class="mv-team">{escape_html(str(_eq_local))}</div>'
                f'<div class="mv-goals">{_goles_html(_eq_local)}</div></div>'
                f'<div><div class="mv-big">{_marcador[_eq_local]}'
                f'<i>–</i>{_marcador[_eq_visitante]}</div>'
                f'<div class="mv-meta">{escape_html(str(dp.get("competicion", "")))}'
                f' · {escape_html(str(dp.get("descripcion", "")))}'
                f' · {escape_html(_fecha_txt)}</div></div>'
                f'<div><div class="mv-team">{escape_html(str(_eq_visitante))}</div>'
                f'<div class="mv-goals">{_goles_html(_eq_visitante)}</div></div>'
                '</div></div>',
                unsafe_allow_html=True)
            if _analitica["n_sin_tipo"]:
                st.caption(
                    f"{_analitica['n_sin_tipo']} marcador(es) de versiones "
                    "anteriores se conservan en la lista de clips, pero no "
                    "entran en las gráficas.")

        with _cont_principal:
            col_comp, col_momento = st.columns([1.05, 1])
            with col_comp:
                _filas = []
                for _fila in _analitica["comparativa"]:
                    _total = _fila["local"] + _fila["visitante"]
                    _ancho_l = 50 * _fila["local"] / _total if _total else 0
                    _ancho_v = 50 * _fila["visitante"] / _total if _total else 0
                    _filas.append(
                        f'<div class="mv-kpi"><span class="r">'
                        f'{_fila["local"]}{_fila["sufijo"]}</span>'
                        f'<div class="mv-bar"><b class="a" '
                        f'style="width:{_ancho_l:.1f}%"></b>'
                        f'<b class="b" style="width:{_ancho_v:.1f}%"></b></div>'
                        f'<span>{_fila["visitante"]}{_fila["sufijo"]}</span></div>'
                        f'<div class="mv-lab">'
                        f'{escape_html(_fila["etiqueta"])}</div>')
                st.markdown(
                    '<div class="mv-card"><h3>Comparativa</h3>'
                    + "".join(_filas)
                    + f'<p class="mv-note">Azul: {escape_html(str(_eq_local))}'
                    f' · Blanco: {escape_html(str(_eq_visitante))}. '
                    'Tiros a puerta incluye los goles.</p></div>',
                    unsafe_allow_html=True)
            with col_momento:
                st.markdown(
                    '<h3 class="mv-section-title">Momento del partido</h3>'
                    '<p class="mv-note">Acciones registradas por tramo de '
                    '15 minutos, sin contar sustituciones.</p>',
                    unsafe_allow_html=True)
                if MPL_DISPONIBLE:
                    _momento = _analitica["momento"]
                    _x = list(range(len(_momento)))
                    _fig, _ax = plt.subplots(figsize=(7.2, 4.1))
                    _fig.patch.set_facecolor("#12161F")
                    _ax.set_facecolor("#12161F")
                    _ancho_barra = 0.38
                    _b1 = _ax.bar(
                        [i - _ancho_barra / 2 for i in _x],
                        [f["local"] for f in _momento], _ancho_barra,
                        color="#3D8BFF", label=str(_eq_local))
                    _b2 = _ax.bar(
                        [i + _ancho_barra / 2 for i in _x],
                        [f["visitante"] for f in _momento], _ancho_barra,
                        color="#EEF1F6", label=str(_eq_visitante))
                    for _barras in (_b1, _b2):
                        for _barra in _barras:
                            _ax.text(
                                _barra.get_x() + _barra.get_width() / 2,
                                _barra.get_height() + 0.12,
                                str(int(_barra.get_height())),
                                ha="center", va="bottom", fontsize=9,
                                color="#EEF1F6", fontweight="bold")
                    _ax.set_xticks(_x)
                    _ax.set_xticklabels([f["etiqueta"] for f in _momento],
                                        color="#9DB1CC")
                    _ax.tick_params(axis="y", colors="#9DB1CC")
                    _ax.set_ylim(0, max(
                        [max(f["local"], f["visitante"])
                         for f in _momento] + [1]) * 1.22)
                    _ax.grid(axis="y", color="#22304A", linewidth=0.7)
                    _ax.set_axisbelow(True)
                    for _lado in ("top", "right", "left"):
                        _ax.spines[_lado].set_visible(False)
                    _ax.spines["bottom"].set_color("#22304A")
                    _ax.legend(frameon=False, labelcolor="#EEF1F6",
                               loc="upper center",
                               bbox_to_anchor=(0.5, 1.14), ncol=2)
                    _fig.tight_layout()
                    _mostrar_figura_streamlit(_fig)
                    plt.close(_fig)

        with _cont_detalle:
            col_ef, col_abp, col_disc = st.columns(3)
            with col_ef:
                _bloques = []
                for _eq in (_eq_local, _eq_visitante):
                    _ef = _analitica["eficiencia"][_eq]
                    _conv = (f"{_ef['conversion']}%" if _ef["conversion"]
                             is not None else "—")
                    _puerta = (f"{_ef['pct_a_puerta']}%"
                               if _ef["pct_a_puerta"] is not None else "—")
                    _bloques.append(
                        f'<p class="mv-note"><b>{escape_html(str(_eq))}</b></p>'
                        f'<div class="mv-stat"><b>{_conv}</b>'
                        '<span>conversión gol / tiro</span></div>'
                        f'<div class="mv-stat"><b>{_puerta}</b>'
                        f'<span>tiros a puerta · {_ef["a_puerta"]} de '
                        f'{_ef["tiros"]}</span></div>')
                st.markdown(
                    '<div class="mv-card"><h3>Eficiencia</h3>'
                    + "".join(_bloques) + "</div>",
                    unsafe_allow_html=True)
            with col_abp:
                _filas = []
                for _etiqueta, _clave in (("Córners", "corners"),
                                          ("Faltas", "faltas"),
                                          ("Centros", "centros")):
                    _filas.append(
                        f'<tr><td>{_etiqueta}</td>'
                        f'<td class="mv-num">'
                        f'{_analitica["balon_parado"][_eq_local][_clave]}</td>'
                        f'<td class="mv-num">'
                        f'{_analitica["balon_parado"][_eq_visitante][_clave]}'
                        '</td></tr>')
                _zonas = []
                for _eq in (_eq_local, _eq_visitante):
                    _zc = _analitica["balon_parado"][_eq]["zonas_corner"]
                    _texto = ", ".join(f"{z}: {n}" for z, n in
                                       sorted(_zc.items())) or "sin zona"
                    _zonas.append(
                        f'<p class="mv-note">Córners de '
                        f'{escape_html(str(_eq))} por zona: '
                        f'{escape_html(_texto)}.</p>')
                st.markdown(
                    '<div class="mv-card"><h3>Balón parado</h3>'
                    '<table class="mv-table"><tr><th></th>'
                    f'<th>{escape_html(str(_eq_local))}</th>'
                    f'<th>{escape_html(str(_eq_visitante))}</th></tr>'
                    + "".join(_filas) + "</table>" + "".join(_zonas)
                    + '<p class="mv-note">Solo lo registrado: no se afirma '
                    'el origen de ningún tiro o gol.</p></div>',
                    unsafe_allow_html=True)
            with col_disc:
                _filas = []
                for _etiqueta, _clave in (("Amarillas", "amarillas"),
                                          ("Rojas", "rojas"),
                                          ("Faltas", "faltas")):
                    _filas.append(
                        f'<tr><td>{_etiqueta}</td>'
                        f'<td class="mv-num">'
                        f'{_analitica["disciplina"][_eq_local][_clave]}</td>'
                        f'<td class="mv-num">'
                        f'{_analitica["disciplina"][_eq_visitante][_clave]}'
                        '</td></tr>')
                _tramos = " · ".join(
                    f"{f['etiqueta']} "
                    f"{_analitica['disciplina'][_eq_local]['faltas_por_tramo'][i]}"
                    f"–{_analitica['disciplina'][_eq_visitante]['faltas_por_tramo'][i]}"
                    for i, f in enumerate(_analitica["momento"]))
                st.markdown(
                    '<div class="mv-card"><h3>Disciplina</h3>'
                    '<table class="mv-table"><tr><th></th>'
                    f'<th>{escape_html(str(_eq_local))}</th>'
                    f'<th>{escape_html(str(_eq_visitante))}</th></tr>'
                    + "".join(_filas) + "</table>"
                    f'<p class="mv-note">Faltas por tramo '
                    f'({escape_html(str(_eq_local))}–'
                    f'{escape_html(str(_eq_visitante))}): '
                    f'{escape_html(_tramos)}.</p></div>',
                    unsafe_allow_html=True)

        with _cont_mapas:
            col_tiros, col_zonas = st.columns(2)
            with col_tiros:
                st.markdown('<h3 class="mv-section-title">Mapa de tiros</h3>',
                            unsafe_allow_html=True)
                _fig, _nota = generar_figura_mapa_tiros(
                    df_editado, _eq_local, _eq_visitante,
                    "#3D8BFF", "#EEF1F6")
                if _fig is None:
                    st.info(_nota)
                else:
                    _mostrar_figura_streamlit(_fig)
                    st.caption(_nota)
                    plt.close(_fig)
            with col_zonas:
                st.markdown(
                    '<h3 class="mv-section-title">Actividad por zonas</h3>',
                    unsafe_allow_html=True)
                _fig, _nota = generar_figura_mapa_zonas(
                    df_editado, _eq_local, _eq_visitante,
                    "#3D8BFF", "#EEF1F6")
                if _fig is None:
                    st.info(_nota)
                else:
                    _mostrar_figura_streamlit(_fig)
                    st.caption(_nota)
                    plt.close(_fig)

        with _cont_jugadores:
            st.markdown(
                '<h3 class="mv-section-title">Jugadores destacados</h3>',
                unsafe_allow_html=True)
            col_jl, col_jv = st.columns(2)
            for _col, _eq in ((col_jl, _eq_local), (col_jv, _eq_visitante)):
                with _col:
                    _destacados = _analitica["destacados"][_eq]
                    if not _destacados:
                        st.info(f"Sin acciones registradas de {_eq}.")
                    else:
                        _filas = "".join(
                            f'<tr><td>{escape_html(j["jugador"])}</td>'
                            f'<td class="mv-num">{j["acciones"]}</td>'
                            f'<td>{escape_html(j["resumen"])}</td></tr>'
                            for j in _destacados)
                        st.markdown(
                            f'<p class="mv-note"><b>'
                            f'{escape_html(str(_eq))}</b></p>'
                            '<table class="mv-table"><tr><th>Jugador</th>'
                            '<th>Acciones</th><th>Detalle</th></tr>'
                            + _filas + "</table>",
                            unsafe_allow_html=True)
            _hay_pases = bool(
                "Evento" in df_editado.columns
                and ((df_editado["Evento"] == "Pase")
                     & (df_editado.get("Detalle", "") == "Completado")).any())
            if _hay_pases:
                with st.expander("Red de pases", expanded=False):
                    _fig, _nota = generar_figura_red_pases(df_editado, dp)
                    if _fig is None:
                        st.info(_nota)
                    else:
                        _mostrar_figura_streamlit(_fig)
                        st.caption(_nota)
                        plt.close(_fig)

        with _cont_clips:
            st.markdown(
                '<h3 class="mv-section-title">Lista de clips por minuto</h3>'
                '<p class="mv-note">Para revisar en la cabina: abre el vídeo '
                'en Partido y salta a cada minuto. El vídeo no sale de tu '
                'ordenador.</p>',
                unsafe_allow_html=True)
            _clips_df = pd.DataFrame([{
                "Minuto": c["minuto"],
                "Acción": c["accion"],
                "Equipo": c["equipo"],
                "Jugador": (c["jugador"] + (f" → {c['receptor']}"
                                            if c["receptor"] else "")),
                "Zona": c["zona"],
                "Nota": c["nota"],
            } for c in _analitica["clips"]])
            st.dataframe(_clips_df, use_container_width=True,
                         hide_index=True,
                         height=min(420, 44 + 35 * len(_clips_df)))

        with _cont_descargas:
            st.markdown('<h3 class="mv-section-title">Descargas</h3>',
                        unsafe_allow_html=True)
            col_pdf, col_datos, col_clips = st.columns(3)
            _nombre_base = f"{_eq_local}_vs_{_eq_visitante}_{dp.get('fecha', '')}"
            with col_pdf:
                try:
                    st.download_button(
                        "📄 Descargar informe PDF",
                        data=manual_reports.exportar_pdf_bytes(
                            dp, _eventos,
                            posesion_estimada=st.session_state.get(
                                "posesion_estimada")),
                        file_name=f"Informe_{_nombre_base}.pdf",
                        mime="application/pdf", type="primary",
                        use_container_width=True)
                except RuntimeError as err:
                    st.info(str(err))
            with col_datos:
                st.download_button(
                    "⬇️ Descargar datos del partido",
                    data=manual_reports.eventos_a_csv_text(
                        _eventos, dp).encode("utf-8"),
                    file_name=f"Datos_del_partido_{_nombre_base}.csv",
                    mime="text/csv", use_container_width=True)
            with col_clips:
                st.download_button(
                    "🎬 Descargar lista de clips",
                    data=manual_reports.clips_a_texto(
                        _eventos, dp).encode("utf-8"),
                    file_name=f"Lista_de_clips_{_nombre_base}.txt",
                    mime="text/plain", use_container_width=True)

        with _cont_ajustes:
            st.markdown(
                '<h3 class="mv-section-title">Posesión estimada y partidos '
                'guardados</h3><p class="mv-note">La posesión no se '
                'calcula desde marcadores sueltos. Si la estimas tú, se '
                'muestra siempre como estimada, no medida.</p>',
                unsafe_allow_html=True)
            col_pos, col_guardar, col_abrir = st.columns(3)
            with col_pos:
                _pos_actual = st.session_state.get("posesion_estimada") or {}
                _pos_local = st.slider(
                    f"Posesión estimada de {_eq_local} (%)",
                    min_value=0, max_value=100,
                    value=int(_pos_actual.get(_eq_local, 50)),
                    key="posesion_estimada_input")
                if st.button("Guardar posesión estimada",
                             use_container_width=True):
                    st.session_state["posesion_estimada"] = {
                        _eq_local: int(_pos_local),
                        _eq_visitante: 100 - int(_pos_local)}
                    st.rerun()
            with col_guardar:
                st.write("")
                if st.button("💾 Guardar este partido", type="primary",
                             use_container_width=True):
                    try:
                        _ruta = manual_reports.guardar_partido(
                            Path("partidos"), dp, _eventos,
                            posesion_estimada=st.session_state.get(
                                "posesion_estimada"))
                        st.success(f"Partido guardado: {_ruta.name}")
                    except (FileExistsError, OSError) as err:
                        st.error(f"No se pudo guardar: {err}")
                if st.button("🔄 Empezar un partido nuevo",
                             use_container_width=True):
                    st.session_state.eventos = []
                    st.session_state.pop("posesion_estimada", None)
                    st.session_state.pagina = "alineaciones"
                    st.rerun()
            with col_abrir:
                _cargar_partido_guardado_ui()
