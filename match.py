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
import threading
import re
import mimetypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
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

# --- Servidor local del vídeo (auto-carga en la pantalla manual) ---
# El navegador no puede abrir un vídeo local solo con su ruta, así que la
# app sirve ese archivo por HTTP (hilo en segundo plano, con soporte de
# rangos para poder buscar por el vídeo, y cabeceras CORS) y la pantalla
# manual lo carga sola con su URL: al indicar la ruta, el vídeo ya
# aparece en el reproductor, sin volver a elegirlo abajo. El selector
# de archivos de la pantalla sigue como alternativa. El servidor vive en
# un global de módulo (cada re-ejecución de Streamlit corre en el mismo
# proceso) para no re-crearlo en cada rerun: mismo puerto, y solo cambia
# el archivo servido cuando cambia la ruta del vídeo. Si el servidor no
# se puede arrancar (p. ej. en un despliegue remoto), servir_video
# devuelve "" y la pantalla cae al selector de archivos.
_VIDEO_SERVE = {"server": None, "port": None, "path": None, "error": ""}


class _VideoFileHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # silenciar el log del servidor
        pass

    def _send_cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Range")
        self.send_header("Access-Control-Expose-Headers",
                         "Content-Range, Accept-Ranges, Content-Length")

    def do_OPTIONS(self):
        self.send_response(204)
        self._send_cors()
        self.send_header("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS")
        self.end_headers()

    def do_HEAD(self):
        self._serve(head_only=True)

    def do_GET(self):
        self._serve(head_only=False)

    def _serve(self, head_only):
        path = _VIDEO_SERVE.get("path")
        if not path or not os.path.isfile(path):
            self.send_response(404)
            self._send_cors()
            self.end_headers()
            return
        try:
            size = os.path.getsize(path)
        except OSError:
            self.send_response(404)
            self._send_cors()
            self.end_headers()
            return
        start, end = 0, size - 1
        rango = self.headers.get("Range")
        if rango:
            m = re.match(r"bytes=(\d*)-(\d*)", rango.strip())
            if m:
                if m.group(1):
                    start = int(m.group(1))
                if m.group(2):
                    end = int(m.group(2))
                end = min(end, size - 1)
                if start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self._send_cors()
                    self.end_headers()
                    return
        length = end - start + 1
        ctype = mimetypes.guess_type(path)[0] or "video/mp4"
        self.send_response(206 if rango else 200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if rango:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self._send_cors()
        self.end_headers()
        if head_only:
            return
        try:
            with open(path, "rb") as f:
                f.seek(start)
                restante = length
                while restante > 0:
                    trozo = f.read(min(1024 * 1024, restante))
                    if not trozo:
                        break
                    self.wfile.write(trozo)
                    restante -= len(trozo)
        except (BrokenPipeError, ConnectionResetError):
            pass


def servir_video(ruta):
    """Sirve el vídeo local por HTTP y devuelve su URL, o "" si no se puede.
    El servidor se crea una sola vez (mismo puerto); si cambia la ruta, solo
    cambia el archivo servido y la URL sigue siendo la misma."""
    ruta = str(ruta)
    if not os.path.isfile(ruta):
        return ""
    # Sin playback_media (era del flujo YOLO): la versión es la fecha de
    # modificación del archivo, para que el navegador no use un vídeo viejo.
    version = int(os.path.getmtime(ruta))
    srv = _VIDEO_SERVE.get("server")
    if srv is not None and _VIDEO_SERVE.get("path") == ruta:
        return f"http://127.0.0.1:{_VIDEO_SERVE['port']}/video.mp4?v={version}"
    _VIDEO_SERVE["path"] = ruta
    if srv is None:
        try:
            srv = ThreadingHTTPServer(("127.0.0.1", 0), _VideoFileHandler)
            srv.daemon_threads = True
            _VIDEO_SERVE["server"] = srv
            _VIDEO_SERVE["port"] = srv.server_address[1]
            _VIDEO_SERVE["error"] = ""
            threading.Thread(target=srv.serve_forever, daemon=True).start()
        except OSError as err:
            _VIDEO_SERVE["server"] = None
            _VIDEO_SERVE["error"] = str(err)
            return ""
    return f"http://127.0.0.1:{_VIDEO_SERVE['port']}/video.mp4?v={version}"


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
if "inicio_tiempo" not in st.session_state:
    st.session_state.inicio_tiempo = None
if "tiempo_acumulado" not in st.session_state:
    st.session_state.tiempo_acumulado = 0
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
        "video_ruta": "",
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
    background: #0B1220;
    color: #E5EAF2;
}
[data-testid="stHeader"] { background: rgba(11,18,32,.94); }
.block-container { max-width: 1560px; padding-top: 1.1rem; padding-bottom: 2.2rem; }
[data-testid="stMainBlockContainer"] h1,
[data-testid="stMainBlockContainer"] h2,
[data-testid="stMainBlockContainer"] h3 { letter-spacing: -.035em; }
[data-testid="stMainBlockContainer"] h4,
[data-testid="stMainBlockContainer"] h5 { color: #DAE4F3; }
[data-testid="stVerticalBlockBorderWrapper"] {
    border-radius: 13px;
}
div[data-testid="stMetric"] {
    background: #131F31; border: 1px solid #233650;
    border-radius: 12px; padding: 12px 16px;
}
[data-testid="stMetricLabel"] { color: #AFC1D6; }
[data-testid="stMetricValue"] { color: #F3F7FC; font-weight: 700; }
div[data-testid="stDataFrame"], div[data-testid="stTable"] {
    border-radius: 10px; overflow: hidden;
}
div[data-testid="stExpander"] {
    background: #121C2B; border: 1px solid #26354C;
    border-radius: 12px;
}
div.stButton > button { border-radius: 10px; font-weight: 600; }
div.stButton > button[kind="primary"] { background: #2869DF; border-color: #2869DF; }
div[data-testid="stAlert"] { border-radius: 10px; }
hr { border-color: #243145; }
.mv-head {
    display:flex; align-items:center; justify-content:space-between;
    flex-wrap:wrap; gap:12px; margin-bottom:10px;
}
.mv-logo { font-weight:800; letter-spacing:.11em; color:#F4F7FB; font-size:1.15rem; }
.mv-logo i { color:#4E92FF; font-style:normal; }
.mv-sub { color:#93A7C0; font-size:.81rem; margin-top:2px; }
.mv-match { color:#BCCCE0; font-size:.88rem; }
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
    Tiempo_video_s, Nota y Origen, para que el CSV de Power BI no cambie.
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
    ax.add_patch(mpatches.Rectangle((0, 0), 105, 68, fill=False, lw=1.5, ec="#333333"))
    ax.plot([52.5, 52.5], [0, 68], color="#333333", lw=1.5)
    ax.add_patch(mpatches.Circle((52.5, 34), 9.15, fill=False, lw=1.5, ec="#333333"))
    ax.plot([52.5], [34], marker="o", ms=3, color="#333333")
    for x0 in (0, 105):
        sgn = 1 if x0 == 0 else -1
        ax.add_patch(mpatches.Rectangle((min(x0, x0 + sgn * 16.5), 13.84), 16.5, 40.32,
                                        fill=False, lw=1.5, ec="#333333"))
        ax.add_patch(mpatches.Rectangle((min(x0, x0 + sgn * 5.5), 24.84), 5.5, 18.32,
                                        fill=False, lw=1.5, ec="#333333"))
        ax.plot([x0 + sgn * 11], [34], marker="o", ms=3, color="#333333")
        ax.add_patch(mpatches.Rectangle((min(x0, x0 - sgn * 2.44), 30.34), 2.44, 7.32,
                                        fill=False, lw=1.5, ec="#333333"))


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
_TIRO_COLORES = {"Gol": "#2E9E44", "A puerta": "#F2A007", "Fuera": "#9E9E9E"}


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
                      pitch_color="white", line_color="#333333", linewidth=1.5)
        pitch.draw(ax=ax)
    else:
        ax.set_xlim(0, 105)
        ax.set_ylim(0, 68)
        ax.set_aspect("equal")
        _dibujar_campo_mano(ax)
    ax.set_xticks([])
    ax.set_yticks([])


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
        bordes.append(color_equipo.get(ev.get("Equipo"), "#666666"))
        n_dibujados += 1
    if n_dibujados == 0:
        return None, "Los tiros registrados no tienen una zona Z1-Z9 válida."
    fig, ax = plt.subplots(figsize=(10, 6.8))
    _campo_en_ax(ax)
    ax.scatter(xs, ys, s=170, c=caras, edgecolors=bordes, linewidths=2.0, zorder=5)
    from matplotlib.lines import Line2D
    leyenda = [
        Line2D([0], [0], marker="o", color="w", markerfacecolor=c, markeredgecolor="#333333",
               markersize=11, label=f"{det} ({sum(1 for f in caras if f == c)})")
        for det, c in _TIRO_COLORES.items() if c in caras
    ]
    leyenda += [
        Line2D([0], [0], marker="o", color="w", markerfacecolor="white",
               markeredgecolor=color_local, markeredgewidth=2.0, markersize=11,
               label=f"Borde: {eq_local}"),
        Line2D([0], [0], marker="o", color="w", markerfacecolor="white",
               markeredgecolor=color_visitante, markeredgewidth=2.0, markersize=11,
               label=f"Borde: {eq_visitante}"),
    ]
    ax.legend(handles=leyenda, loc="upper center", bbox_to_anchor=(0.5, -0.02),
              ncol=3, frameon=False, fontsize=10)
    ax.set_title(f"Mapa de tiros — {eq_local} vs {eq_visitante} "
                 f"({n_dibujados} tiros)", fontsize=13)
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
                edgecolor="#333333", lw=0.8, zorder=2))
            ax.text(cx - _ZONA_ANCHO / 2 + 1.5, cy + _ZONA_ALTO / 2 - 3.5, z,
                    fontsize=8, color="#555555", ha="left", va="top", zorder=4)
            ax.text(cx, cy, str(n), fontsize=14, fontweight="bold",
                    color="#111111" if n > 0 else "#BBBBBB",
                    ha="center", va="center", zorder=4)
        ax.set_title(f"{equipo} ({sum(conteo.values())} eventos)", fontsize=12)
    fig.suptitle("Actividad por zonas — eventos etiquetados a mano", fontsize=13)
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
    color_equipo = {eq_local: dp.get("color_local", "#1E88E5"),
                    eq_visitante: dp.get("color_visitante", "#E53935")}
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
                    fontsize=11, color="#888888")
            ax.set_title(f"{equipo} (0 pases)", fontsize=12)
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
                    fontweight="bold", color="#333333", ha="center",
                    va="bottom", zorder=4)
        for etiqueta, total in implicados.items():
            x, y = _posicion_jugador_formacion(dp, equipo, etiqueta)
            ax.scatter([x], [y], s=180 + 90 * min(total, 12),
                       c=color_equipo[equipo], edgecolors="white",
                       linewidths=1.5, zorder=5)
            # Etiqueta corta (dorsal + primer nombre) para que no se
            # solapen las de jugadores cercanos en la misma línea.
            _partes = etiqueta.split(" ", 1)
            _corto = _partes[0] + (" " + _partes[1].split()[0]
                                   if len(_partes) > 1 else "")
            ax.text(x, y - 4.5, _corto, fontsize=8, ha="center",
                    va="top", zorder=6)
        ax.set_title(f"{equipo} ({n_pases} pases)", fontsize=12)
    if not alguna:
        plt.close(fig)
        return None, "Sin pases completados con pasador y receptor en este partido."
    fig.suptitle("Red de pases — solo pases completados, registrados en vivo",
                 fontsize=13)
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
        dp["video_ruta"] = st.text_input("Vídeo del partido (ruta local, opcional)", dp.get("video_ruta", ""))
        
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
# de más de 5 GB. La ruta local con el servidor HTTP de rangos sigue
# como segunda vía y su URL se pasa al componente. Como el HTML sí lee
# video.currentTime, el minuto de partido se calcula solo (tiempo de
# vídeo menos saque) y ya no hay que escribir el MM:SS a mano.
# El cronómetro en vivo sigue en la cabecera Streamlit de esta pantalla,
# con el selector de fuente del minuto: si la fuente es «Cronómetro en
# vivo», al marcar en la botonera HTML se guarda el minuto del
# cronómetro y no se guarda tiempo de vídeo. Un solo registro unificado:
# todo evento del componente se normaliza con
# manual_events.normalizar_evento_componente y se valida con
# registrar_marcador antes de guardarse; nada se guarda solo desde JS.
# Sin YOLO: nada se detecta solo.
elif st.session_state.pagina == "partido":
    dp = st.session_state.datos_partido
    equipos_partido = [dp["eq_local"], dp["eq_visitante"]]
    if "video_saque_s" not in st.session_state:
        st.session_state.video_saque_s = 0
    if "fuente_minuto" not in st.session_state:
        st.session_state.fuente_minuto = "Vídeo"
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

    def segundos_transcurridos():
        transcurrido = st.session_state.tiempo_acumulado
        if st.session_state.inicio_tiempo is not None:
            transcurrido += int(time.time() - st.session_state.inicio_tiempo)
        return transcurrido

    def obtener_minuto():
        transcurrido = segundos_transcurridos()
        return f"{transcurrido // 60:02d}:{transcurrido % 60:02d}"

    @st.fragment(run_every="1s")
    def mostrar_reloj():
        transcurrido = segundos_transcurridos()
        st.metric("Tiempo", obtener_minuto())
        st.progress(min(transcurrido / (90 * 60), 1.0), text="Progreso (90 min)")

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

    # Cabecera Streamlit: volver, cronómetro en vivo, fuente del minuto
    # y finalizar. Equipo, periodo, jugador, zona y botonera viven en el
    # HTML de abajo.
    col_volver, col_crono, col_fuente, col_finalizar = st.columns(
        [1, 2, 1.8, 1.3])
    with col_volver:
        if st.button("⬅️ Alineaciones", use_container_width=True):
            st.session_state.pagina = "alineaciones"
            st.rerun()
    with col_crono:
        c1, c2, c3 = st.columns(3)
        if c1.button("▶️", use_container_width=True, help="Iniciar"):
            if st.session_state.inicio_tiempo is None:
                st.session_state.inicio_tiempo = time.time()
        if c2.button("⏸️", use_container_width=True, help="Pausar"):
            if st.session_state.inicio_tiempo is not None:
                st.session_state.tiempo_acumulado += int(
                    time.time() - st.session_state.inicio_tiempo)
                st.session_state.inicio_tiempo = None
        if c3.button("⏹️", use_container_width=True, help="Parar"):
            st.session_state.inicio_tiempo = None
            st.session_state.tiempo_acumulado = 0
        mostrar_reloj()
    with col_fuente:
        fuente_minuto = st.radio(
            "Fuente del minuto al marcar",
            ["Vídeo", "Cronómetro en vivo"], horizontal=True,
            key="fuente_minuto",
            help="Vídeo: se guarda el minuto de partido calculado en la "
                 "pantalla HTML y el tiempo de vídeo. Cronómetro en vivo: "
                 "al pulsar la botonera HTML se guarda el minuto del "
                 "cronómetro de arriba y no se guarda tiempo de vídeo.")
    with col_finalizar:
        st.write("")
        if st.button("🏁 Finalizar Partido", type="primary",
                     use_container_width=True):
            st.session_state.pagina = "final"
            st.rerun()

    # Segunda vía de vídeo: ruta local servida con rangos. La vía
    # principal para archivos grandes es seleccionar el archivo en la
    # pantalla HTML, sin subirlo al servidor.
    ruta_video = st.text_input(
        "Ruta local del vídeo (opcional, segunda vía)",
        value=st.session_state.get("video_ruta_texto", dp.get("video_ruta", "")),
        placeholder=r"C:\Videos\partido.mp4",
        key="video_ruta_texto",
        help="Si indicas una ruta de este equipo, la app sirve ese archivo "
             "en local con rangos y la pantalla HTML lo reproduce. Para "
             "vídeos de más de 5 GB, selecciona el archivo en la pantalla "
             "HTML: se reproduce desde tu disco sin subirlo al servidor.")
    if ruta_video is not None:
        dp["video_ruta"] = ruta_video.strip()
    _url_video_local = ""
    if ruta_video and ruta_video.strip():
        if os.path.isfile(ruta_video.strip()):
            _url_video_local = servir_video(ruta_video.strip())
            if not _url_video_local:
                st.warning("No se pudo servir el vídeo en local. "
                           "Selecciona el archivo en la pantalla HTML.")
        else:
            st.warning("Esa ruta no es un archivo de vídeo existente en "
                       "este equipo. Selecciona el archivo en la "
                       "pantalla HTML.")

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
        video_url=_url_video_local,
        marcadores=_marcadores_html,
        key="partido_html",
        default=None,
        height=1240,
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
                if fuente_minuto == "Vídeo":
                    _minuto = _evento["minuto"]
                    _tiempo_video_s = _evento["tiempo_video_s"]
                else:
                    _minuto = obtener_minuto()
                    _tiempo_video_s = None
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

    col_b1, col_b2 = st.columns([1, 3])
    with col_b1:
        if st.button("⬅️ Volver al Partido", use_container_width=True):
            st.session_state.pagina = "partido"
            st.rerun()
    with col_b2:
        st.markdown(f"### 📊 Menú Final y Post-Partido: {dp['eq_local']} vs {dp['eq_visitante']} ({dp['descripcion']})")

    st.divider()

    if not st.session_state.eventos:
        st.warning("⚠️ No hay eventos registrados en este partido.")
        _guardados_vacios = manual_reports.listar_partidos_guardados(Path("partidos"))
        if _guardados_vacios:
            st.markdown("#### 💾 Cargar un partido guardado")
            _cargar_partido_guardado_ui()
    else:
        df_base = pd.DataFrame(st.session_state.eventos)

        st.markdown("#### 🛠️ Desglose y Modificación del CSV")
        st.caption("Edita cualquier celda antes de generar el archivo definitivo para Power BI[cite: 1].")
        
        df_editado = st.data_editor(df_base, num_rows="dynamic", use_container_width=True, key="editor_csv_final")

        st.divider()
        st.markdown("#### 📈 Estadísticas Resumidas")
        st.caption("Solo con marcadores manuales. El marcador es el de los goles marcados a mano.")
        _marcadores, _n_sin_tipo = manual_reports.marcadores_desde_eventos(
            df_editado.to_dict("records"),
            [dp["eq_local"], dp["eq_visitante"]])
        _resumen = resumen_partido(
            _marcadores, [dp["eq_local"], dp["eq_visitante"]])
        _goles_l = _resumen["marcador"][dp["eq_local"]]
        _goles_v = _resumen["marcador"][dp["eq_visitante"]]
        st.markdown(f"### ⚽ {dp['eq_local']} {_goles_l} – {_goles_v} {dp['eq_visitante']}")
        if _n_sin_tipo:
            st.info(f"{_n_sin_tipo} evento(s) de versiones anteriores (p. ej. Tarjeta genérica o Ataque Posicional) no tienen tipo manual: se conservan en la tabla y en el CSV, pero no entran en los conteos por tipo.")
        _etiquetas_tipo = {"gol": "Goles", "tiro_puerta": "Tiros a puerta", "tiro_fuera": "Tiros fuera", "corner": "Córners", "falta": "Faltas", "amarilla": "Amarillas", "roja": "Rojas", "fuera_juego": "Fueras de juego", "sustitucion": "Sustituciones", "parada": "Paradas", "perdida": "Pérdidas", "recuperacion": "Recuperaciones", "pase": "Pases", "centro": "Centros"}
        _filas_resumen = [{"Tipo": _etiquetas_tipo[t],
                           dp["eq_local"]: _resumen["por_equipo"][dp["eq_local"]][t],
                           dp["eq_visitante"]: _resumen["por_equipo"][dp["eq_visitante"]][t]}
                          for t in _etiquetas_tipo]
        st.dataframe(pd.DataFrame(_filas_resumen), use_container_width=True, hide_index=True)

        col_st1, col_st2 = st.columns(2)
        with col_st1:
            st.markdown("**📊 Conteo por Tipo de Evento:**")
            if "Evento" in df_editado.columns:
                res_ev = df_editado["Evento"].value_counts().reset_index()
                res_ev.columns = ["Evento", "Total"]
                st.dataframe(res_ev, use_container_width=True, hide_index=True)
        
        with col_st2:
            st.markdown("**📍 Conteo por Zona del Campo:**")
            if "Zona" in df_editado.columns:
                res_zn = df_editado["Zona"].value_counts().reset_index()
                res_zn.columns = ["Zona", "Total"]
                st.dataframe(res_zn, use_container_width=True, hide_index=True)

        st.divider()
        st.markdown("#### 🎯 Visualizaciones (desde lo etiquetado a mano)")
        st.caption("Solo con lo registrado a mano (en vivo o sobre vídeo). La red de "
                   "pases usa los pases con pasador y receptor de la acción "
                   "\"Pase\"; sin pases registrados no se dibuja.")

        fig_tiros, nota_tiros = generar_figura_mapa_tiros(
            df_editado, dp["eq_local"], dp["eq_visitante"],
            dp.get("color_local", "#1E88E5"), dp.get("color_visitante", "#E53935"))
        if fig_tiros is None:
            st.info(f"🎯 Mapa de tiros: {nota_tiros}")
        else:
            _mostrar_figura_streamlit(fig_tiros)
            st.caption(nota_tiros)
            plt.close(fig_tiros)

        fig_zonas, nota_zonas = generar_figura_mapa_zonas(
            df_editado, dp["eq_local"], dp["eq_visitante"],
            dp.get("color_local", "#1E88E5"), dp.get("color_visitante", "#E53935"))
        if fig_zonas is None:
            st.info(f"📍 Actividad por zonas: {nota_zonas}")
        else:
            _mostrar_figura_streamlit(fig_zonas)
            st.caption(nota_zonas)
            plt.close(fig_zonas)

        fig_red, nota_red = generar_figura_red_pases(df_editado, dp)
        if fig_red is None:
            st.info(f"🔗 Red de pases: {nota_red}")
        else:
            _mostrar_figura_streamlit(fig_red)
            st.caption(nota_red)
            plt.close(fig_red)

        _guardados = manual_reports.listar_partidos_guardados(Path("partidos"))
        if _guardados:
            st.info(f"📈 Partidos guardados en local: {len(_guardados)}. El histórico ya existe: guarda cada jornada y podrás compararlas (la comparativa por jornada es una mejora pendiente).")
        else:
            st.info("📈 Tendencias por jornada: no disponibles todavía. Guarda este partido en local y los siguientes se podrán comparar con él.")

        st.markdown("#### 💾 Posesión estimada y guardado local")
        st.caption("La posesión NO se calcula: no se puede medir desde marcadores sueltos. Si la estimas tú, se guarda y se muestra siempre como «estimada por el usuario, no medida».")
        _pos_actual = st.session_state.get("posesion_estimada") or {}
        _pos_local = st.number_input(
            f"Posesión estimada de {dp['eq_local']} (%) — opcional",
            min_value=0, max_value=100,
            value=int(_pos_actual.get(dp["eq_local"], 50)),
            key="posesion_estimada_input")
        if st.button("Guardar posesión estimada", key="guardar_posesion_btn"):
            st.session_state["posesion_estimada"] = {
                dp["eq_local"]: int(_pos_local),
                dp["eq_visitante"]: 100 - int(_pos_local)}
            st.success(f"Posesión estimada guardada: {dp['eq_local']} {int(_pos_local)}% – {dp['eq_visitante']} {100 - int(_pos_local)}% (estimada por el usuario, no medida).")
        _pos = st.session_state.get("posesion_estimada")
        if _pos:
            st.caption(f"Posesión estimada por el usuario, no medida: {dp['eq_local']} {_pos.get(dp['eq_local'])}% – {dp['eq_visitante']} {_pos.get(dp['eq_visitante'])}%")
        col_g1, col_g2 = st.columns(2)
        with col_g1:
            if st.button("💾 Guardar partido en local", type="primary", use_container_width=True):
                try:
                    _ruta_guardado = manual_reports.guardar_partido(
                        Path("partidos"), dp, df_editado.to_dict("records"),
                        posesion_estimada=st.session_state.get("posesion_estimada"))
                    st.success(f"Partido guardado en {_ruta_guardado}")
                except FileExistsError as err:
                    st.error(str(err))
                except OSError as err:
                    st.error(f"No se pudo guardar el partido: {err}")
        with col_g2:
            _cargar_partido_guardado_ui()

        st.divider()

        col_down1, col_down2 = st.columns([2, 2])
        with col_down1:
            csv_final = manual_reports.eventos_a_csv_text(
                df_editado.to_dict("records"), dp).encode("utf-8")
            st.download_button(
                label="📥 Descargar CSV Definitivo para Power BI",
                data=csv_final,
                file_name=f"FINAL_{dp['eq_local']}_vs_{dp['eq_visitante']}_{dp['fecha']}.csv",
                mime="text/csv",
                type="primary",
                use_container_width=True
            )
            st.download_button(
                label="📥 Descargar JSON del partido",
                data=manual_reports.partido_a_json(
                    dp, df_editado.to_dict("records"),
                    posesion_estimada=st.session_state.get("posesion_estimada")).encode("utf-8"),
                file_name=f"PARTIDO_{dp['eq_local']}_vs_{dp['eq_visitante']}_{dp['fecha']}.json",
                mime="application/json",
                use_container_width=True
            )
            try:
                _excel_bytes = manual_reports.exportar_excel_bytes(
                    dp, df_editado.to_dict("records"),
                    posesion_estimada=st.session_state.get("posesion_estimada"))
                st.download_button(
                    label="📥 Descargar Excel",
                    data=_excel_bytes,
                    file_name=f"PARTIDO_{dp['eq_local']}_vs_{dp['eq_visitante']}_{dp['fecha']}.xlsx",
                    mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    use_container_width=True
                )
            except RuntimeError as err:
                st.info(f"Excel: {err}")
            try:
                _pdf_bytes = manual_reports.exportar_pdf_bytes(
                    dp, df_editado.to_dict("records"),
                    posesion_estimada=st.session_state.get("posesion_estimada"))
                st.download_button(
                    label="📥 Descargar PDF",
                    data=_pdf_bytes,
                    file_name=f"PARTIDO_{dp['eq_local']}_vs_{dp['eq_visitante']}_{dp['fecha']}.pdf",
                    mime="application/pdf",
                    use_container_width=True
                )
            except RuntimeError as err:
                st.info(f"PDF: {err}")
        with col_down2:
            if st.button("🔄 Borrar datos y empezar nuevo partido", use_container_width=True):
                st.session_state.eventos = []
                st.session_state.pop("posesion_estimada", None)
                st.session_state.pagina = "alineaciones"
                st.rerun()
