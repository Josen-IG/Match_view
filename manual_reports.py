"""Exportación y guardado local de partidos MANUALES de Match_view.

Sin YOLO, sin tracking, sin modelos: todo sale de los marcadores que
pone un usuario (``manual_events.py``) y de los datos del partido.

Contenido:
- Datos del partido en CSV con las columnas históricas de la app
  (ID, Temporada, Competicion, Fecha, Descripcion, Periodo, Minuto,
  Equipo, Zona, Evento, Detalle, Jugador, Receptor). En pantalla se
  ofrece como «Descargar datos del partido», sin lenguaje técnico.
- Guardado interno del partido para reabrirlo desde la propia app
  (no es una descarga visible para el entrenador).
- Analítica visual de Resultados, lista de clips por minuto e informe
  PDF presentable (reportlab).
- Guardado local en ``partidos/YYYY-MM-DD_Local_vs_Visitante_Jnn.json``.

Posesión: NO se calcula aquí. Si el usuario introduce una posesión
estimada, se guarda con la etiqueta "estimada por el usuario, no
medida" y se muestra así en Resultados y en el PDF.

Solo stdlib salvo el PDF (reportlab).
"""

from __future__ import annotations

import csv
import io
import json
import math
import re
from datetime import date, datetime
from pathlib import Path

from manual_events import crear_marcador, resumen_partido

# Columnas históricas de los datos del partido: no se tocan para que
# los archivos ya descargados sigan siendo compatibles.
COLUMNAS_DATOS_PARTIDO = [
    "ID", "Temporada", "Competicion", "Fecha", "Descripcion", "Periodo",
    "Minuto", "Equipo", "Zona", "Evento", "Detalle", "Jugador", "Receptor",
]

POSESION_ETIQUETA = "estimada por el usuario, no medida"

# (Evento, Detalle) de la tabla histórica -> tipo de manual_events.
# Los tipos antiguos sin equivalente manual ("Disciplina/Tarjeta",
# "Ataque/Posicional", "Ataque/Transición") quedan fuera del resumen:
# se conservan en la tabla y en el CSV, pero no entran en los conteos.
MAPA_EVENTO_TIPO = {
    ("Tiro", "Gol"): "gol",
    ("Tiro", "A puerta"): "tiro_puerta",
    ("Tiro", "Fuera"): "tiro_fuera",
    ("ABP", "Córner"): "corner",
    ("Falta", "Cometida"): "falta",
    ("Falta", "Fuera de juego"): "fuera_juego",
    ("Disciplina", "Amarilla"): "amarilla",
    ("Disciplina", "Roja"): "roja",
    ("Sustitución", "Cambio"): "sustitucion",
    ("Portero", "Parada"): "parada",
    ("Posesión", "Pérdida"): "perdida",
    ("Defensa", "Recuperación"): "recuperacion",
    ("Pase", "Completado"): "pase",
    ("Pase", "Fallido"): "pase",
    ("Ataque", "Centro"): "centro",
}


def _limpiar(valor):
    """NaN (pandas) -> None; escalares numpy -> su equivalente Python.

    Los eventos que llegan desde st.data_editor traen np.int64 / NaN;
    sin esto, json.dumps del guardado fallaría.
    """
    if hasattr(valor, "item"):
        try:
            valor = valor.item()
        except Exception:  # noqa: BLE001
            pass
    if isinstance(valor, float) and math.isnan(valor):
        return None
    return valor


def _limpiar_dict(d: dict) -> dict:
    return {k: _limpiar(v) for k, v in d.items()}


def _texto(valor) -> str:
    """Celda de evento a texto: None/NaN/vacío -> ''."""
    valor = _limpiar(valor)
    if valor is None:
        return ""
    return str(valor)


def _fecha_iso(fecha) -> str:
    if isinstance(fecha, (datetime, date)):
        return fecha.isoformat()
    return str(fecha)


def _jornada_num(descripcion) -> int:
    match = re.search(r"(\d+)", str(descripcion or ""))
    return int(match.group(1)) if match else 0


def _sanitizar(nombre: str) -> str:
    """Nombre de equipo a parte segura de un nombre de archivo."""
    nombre = re.sub(r"[^\w\s\-]", "", str(nombre), flags=re.UNICODE)
    nombre = re.sub(r"\s+", "_", nombre.strip())
    return nombre or "Equipo"


def partido_id(fecha, local: str, visitante: str, jornada) -> str:
    """Identidad única del partido: fecha + equipos + jornada."""
    return (f"{_fecha_iso(fecha)}_{_sanitizar(local)}-vs-"
            f"{_sanitizar(visitante)}_J{_jornada_num(jornada)}")


def nombre_archivo_partido(fecha, local: str, visitante: str, jornada) -> str:
    """partidos/YYYY-MM-DD_Local_vs_Visitante_Jnn.json"""
    return partido_id(fecha, local, visitante, jornada) + ".json"


def marcadores_desde_eventos(eventos: list[dict], equipos: list[str]):
    """Reconstruye Marcadores desde los dicts de la tabla histórica.

    Devuelve (marcadores, n_sin_tipo): los eventos sin tipo manual
    (p. ej. Tarjeta genérica antigua) no se pueden contar por tipo.
    No valida contra la convocatoria: un partido cargado puede citar
    jugadores que ya no están en la plantilla actual.
    """
    marcadores = []
    n_sin_tipo = 0
    for ev in eventos:
        ev = _limpiar_dict(dict(ev))
        tipo = MAPA_EVENTO_TIPO.get(
            (str(ev.get("Evento") or "").strip(),
             str(ev.get("Detalle") or "").strip()))
        if tipo is None:
            n_sin_tipo += 1
            continue
        try:
            marcadores.append(crear_marcador(
                tipo, ev.get("Equipo"), str(ev.get("Minuto") or "00:00"),
                equipos, convocatoria=None,
                periodo=ev.get("Periodo") or "1ª Parte",
                jugador=_texto(ev.get("Jugador")) or None,
                jugador_2=_texto(ev.get("Receptor")) or None,
                zona=_texto(ev.get("Zona")) or None,
                nota=_texto(ev.get("Nota")),
                tiempo_video_s=ev.get("Tiempo_video_s"),
                detalle=_texto(ev.get("Detalle")) or None,
                id=int(ev.get("ID") or 0)))
        except (ValueError, TypeError):
            n_sin_tipo += 1
    return marcadores, n_sin_tipo


def partido_a_dict(datos_partido: dict, eventos: list[dict],
                   posesion_estimada: dict | None = None) -> dict:
    """Dict completo del partido, listo para JSON."""
    dp = _limpiar_dict(dict(datos_partido))
    dp["fecha"] = _fecha_iso(dp.get("fecha"))
    return {
        "version": "manual-1",
        "partido_id": partido_id(dp.get("fecha"), dp.get("eq_local", "?"),
                                 dp.get("eq_visitante", "?"),
                                 dp.get("descripcion", "")),
        "datos_partido": dp,
        "eventos": [_limpiar_dict(dict(e)) for e in eventos],
        "posesion_estimada": posesion_estimada,
        "posesion_etiqueta": POSESION_ETIQUETA if posesion_estimada else None,
    }


def partido_a_json(datos_partido: dict, eventos: list[dict],
                   posesion_estimada: dict | None = None) -> str:
    return json.dumps(partido_a_dict(datos_partido, eventos, posesion_estimada),
                      ensure_ascii=False, indent=2)


def guardar_partido(carpeta, datos_partido: dict, eventos: list[dict],
                    posesion_estimada: dict | None = None) -> Path:
    """Guarda el partido en partidos/<nombre>.json.

    Si el archivo ya existe y es EL MISMO partido (mismo partido_id),
    se actualiza. Si existe y es OTRO partido, se lanza FileExistsError
    y no se sobrescribe nada.
    """
    carpeta = Path(carpeta)
    carpeta.mkdir(parents=True, exist_ok=True)
    datos = partido_a_dict(datos_partido, eventos, posesion_estimada)
    ruta = carpeta / nombre_archivo_partido(
        datos["datos_partido"].get("fecha"),
        datos["datos_partido"].get("eq_local", "?"),
        datos["datos_partido"].get("eq_visitante", "?"),
        datos["datos_partido"].get("descripcion", ""))
    if ruta.is_file():
        try:
            existente = json.loads(ruta.read_text(encoding="utf-8"))
            if existente.get("partido_id") != datos["partido_id"]:
                raise FileExistsError(
                    f"Ya existe {ruta.name} con otro partido "
                    f"({existente.get('partido_id')}); no se sobrescribe. "
                    "Cambia la fecha, los equipos o la jornada.")
        except json.JSONDecodeError:
            raise FileExistsError(
                f"Ya existe {ruta.name} y no se puede leer; no se "
                "sobrescribe. Renómbralo o bórralo a mano.")
    ruta.write_text(json.dumps(datos, ensure_ascii=False, indent=2),
                    encoding="utf-8")
    return ruta


def cargar_partido(ruta) -> dict:
    """Lee un JSON de partido guardado. Lanza OSError / ValueError."""
    datos = json.loads(Path(ruta).read_text(encoding="utf-8"))
    if not isinstance(datos, dict) or "datos_partido" not in datos:
        raise ValueError(f"{ruta}: no es un JSON de partido manual válido.")
    return datos


def partido_a_sesion(datos: dict):
    """JSON cargado -> (datos_partido, eventos, posesion_estimada).

    La fecha vuelve a ser ``date`` para que Streamlit la acepte en
    ``date_input`` y en los selectores.
    """
    dp = dict(datos.get("datos_partido") or {})
    # Partidos guardados con la antigua ruta local de vídeo: el campo
    # ya no se usa (el vídeo se selecciona en el navegador) y se ignora.
    dp.pop("video_ruta", None)
    try:
        dp["fecha"] = datetime.strptime(str(dp.get("fecha")), "%Y-%m-%d").date()
    except (ValueError, TypeError):
        dp["fecha"] = date.today()
    eventos = [dict(e) for e in (datos.get("eventos") or [])]
    return dp, eventos, datos.get("posesion_estimada")


def listar_partidos_guardados(carpeta) -> list[dict]:
    """Partidos guardados, ordenados por nombre (fecha, equipos, jornada)."""
    carpeta = Path(carpeta)
    if not carpeta.is_dir():
        return []
    lista = []
    for ruta in sorted(carpeta.glob("*.json")):
        try:
            datos = json.loads(ruta.read_text(encoding="utf-8"))
            dp = datos.get("datos_partido") or {}
            lista.append({
                "path": str(ruta),
                "partido_id": datos.get("partido_id") or ruta.stem,
                "fecha": dp.get("fecha", "?"),
                "local": dp.get("eq_local", "?"),
                "visitante": dp.get("eq_visitante", "?"),
                "jornada": dp.get("descripcion", "?"),
                "n_eventos": len(datos.get("eventos") or []),
            })
        except (OSError, ValueError):
            continue
    return lista


def eventos_a_csv_text(eventos: list[dict], datos_partido: dict) -> str:
    """Datos del partido en CSV, con las columnas históricas de la app.

    Los eventos ya traen Temporada/Competicion/Fecha/Descripcion en la
    tabla de la app; si falta alguno, se completa desde datos_partido.
    """
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=COLUMNAS_DATOS_PARTIDO,
                            extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    for ev in eventos:
        ev = _limpiar_dict(dict(ev))
        fila = {
            "ID": ev.get("ID", ""),
            "Temporada": ev.get("Temporada", datos_partido.get("temporada", "")),
            "Competicion": ev.get("Competicion", datos_partido.get("competicion", "")),
            "Fecha": ev.get("Fecha", _fecha_iso(datos_partido.get("fecha", ""))),
            "Descripcion": ev.get("Descripcion", datos_partido.get("descripcion", "")),
            "Periodo": ev.get("Periodo", ""),
            "Minuto": ev.get("Minuto", ""),
            "Equipo": ev.get("Equipo", ""),
            "Zona": _texto(ev.get("Zona")),
            "Evento": ev.get("Evento", ""),
            "Detalle": ev.get("Detalle", ""),
            "Jugador": _texto(ev.get("Jugador")),
            "Receptor": _texto(ev.get("Receptor")),
        }
        writer.writerow(fila)
    return buffer.getvalue()


def _resumen_para_export(datos_partido: dict, eventos: list[dict]) -> dict:
    equipos = [datos_partido.get("eq_local", "?"),
               datos_partido.get("eq_visitante", "?")]
    marcadores, n_sin_tipo = marcadores_desde_eventos(eventos, equipos)
    resumen = resumen_partido(marcadores, equipos)
    resumen["n_sin_tipo"] = n_sin_tipo
    return resumen


# --- Analítica visual de Resultados -------------------------------------
# Todo sale de marcadores manuales. Nada se estima salvo la posesión que
# introduce el usuario, siempre etiquetada como estimada y no medida.

ETIQUETAS_TIPO = {
    "gol": "Goles", "tiro_puerta": "Tiros a puerta",
    "tiro_fuera": "Tiros fuera", "corner": "Córners",
    "falta": "Faltas", "amarilla": "Amarillas", "roja": "Rojas",
    "fuera_juego": "Fueras de juego", "sustitucion": "Sustituciones",
    "parada": "Paradas", "perdida": "Pérdidas",
    "recuperacion": "Recuperaciones", "pase": "Pases", "centro": "Centros",
}

_ETIQUETA_ACCION = {
    "gol": "Gol", "tiro_puerta": "Tiro a puerta",
    "tiro_fuera": "Tiro fuera", "corner": "Córner", "falta": "Falta",
    "amarilla": "Tarjeta amarilla", "roja": "Tarjeta roja",
    "fuera_juego": "Fuera de juego", "sustitucion": "Sustitución",
    "parada": "Parada", "perdida": "Pérdida",
    "recuperacion": "Recuperación", "pase": "Pase", "centro": "Centro",
}


def _segundos_evento(ev: dict) -> int:
    valor = _limpiar(ev.get("Minuto_s"))
    if isinstance(valor, (int, float)):
        return max(0, int(valor))
    texto = _texto(ev.get("Minuto"))
    match = re.match(r"^(\d{1,3}):([0-5]\d)$", texto)
    if match:
        return int(match.group(1)) * 60 + int(match.group(2))
    return 0


def _mmss(segundos) -> str:
    segundos = max(0, int(segundos or 0))
    return f"{segundos // 60:02d}:{segundos % 60:02d}"


def lista_clips(eventos: list[dict]) -> list[dict]:
    """Clips para revisar en la cabina, ordenados por minuto.

    No son archivos de vídeo: el vídeo nunca sale del ordenador del
    usuario, así que la lista solo dice qué minuto abrir en Partido.
    """
    clips = []
    for ev in sorted((dict(e) for e in eventos), key=_segundos_evento):
        ev = _limpiar_dict(ev)
        tipo = MAPA_EVENTO_TIPO.get(
            (_texto(ev.get("Evento")).strip(),
             _texto(ev.get("Detalle")).strip()))
        accion = _ETIQUETA_ACCION.get(tipo) or " ".join(
            x for x in (_texto(ev.get("Evento")).strip(),
                        _texto(ev.get("Detalle")).strip()) if x) or "Acción"
        if tipo == "pase" and _texto(ev.get("Detalle")).strip() == "Fallido":
            accion = "Pase fallido"
        segundos = _segundos_evento(ev)
        tiempo_video = _limpiar(ev.get("Tiempo_video_s"))
        clips.append({
            "minuto_s": segundos,
            "minuto": _mmss(segundos),
            "minuto_texto": f"{segundos // 60}'",
            "equipo": _texto(ev.get("Equipo")),
            "accion": accion,
            "jugador": _texto(ev.get("Jugador")),
            "receptor": _texto(ev.get("Receptor")),
            "zona": _texto(ev.get("Zona")),
            "nota": _texto(ev.get("Nota")),
            "tiempo_video": (_mmss(tiempo_video)
                             if isinstance(tiempo_video, (int, float))
                             else ""),
        })
    return clips


def clips_a_texto(eventos: list[dict], datos_partido: dict) -> str:
    """Lista de clips en texto plano, legible sin conocimientos técnicos."""
    local = datos_partido.get("eq_local", "?")
    visitante = datos_partido.get("eq_visitante", "?")
    lineas = [
        f"Lista de clips — {local} vs {visitante}",
        f"{datos_partido.get('competicion', '')} · "
        f"{datos_partido.get('descripcion', '')} · "
        f"{_fecha_iso(datos_partido.get('fecha', ''))}",
        "",
        "Abre el vídeo en la pantalla Partido y salta a cada minuto.",
        "",
    ]
    for clip in lista_clips(eventos):
        partes = [clip["minuto"], clip["accion"], clip["equipo"]]
        if clip["jugador"]:
            partes.append(clip["jugador"])
        if clip["receptor"]:
            partes.append(f"→ {clip['receptor']}")
        if clip["zona"]:
            partes.append(clip["zona"])
        if clip["tiempo_video"]:
            partes.append(f"vídeo {clip['tiempo_video']}")
        if clip["nota"]:
            partes.append(clip["nota"])
        lineas.append(" · ".join(partes))
    if len(lineas) == 6:
        lineas.append("Sin clips: todavía no hay marcadores.")
    return "\n".join(lineas) + "\n"


def analitica_partido(eventos: list[dict], datos_partido: dict,
                      posesion_estimada: dict | None = None) -> dict:
    """Agregaciones puras para la pantalla Resultados y el informe PDF."""
    equipos = [datos_partido.get("eq_local", "?"),
               datos_partido.get("eq_visitante", "?")]
    local, visitante = equipos
    marcadores, n_sin_tipo = marcadores_desde_eventos(eventos, equipos)
    resumen = resumen_partido(marcadores, equipos)
    por_equipo = resumen["por_equipo"]

    def tiros(eq):
        c = por_equipo[eq]
        return c["gol"] + c["tiro_puerta"] + c["tiro_fuera"]

    def a_puerta(eq):
        c = por_equipo[eq]
        return c["gol"] + c["tiro_puerta"]

    comparativa = [
        ("tiros", "Tiros", tiros(local), tiros(visitante), ""),
        ("tiros_puerta", "Tiros a puerta", a_puerta(local),
         a_puerta(visitante), ""),
        ("corner", "Córners", por_equipo[local]["corner"],
         por_equipo[visitante]["corner"], ""),
        ("centro", "Centros", por_equipo[local]["centro"],
         por_equipo[visitante]["centro"], ""),
        ("falta", "Faltas", por_equipo[local]["falta"],
         por_equipo[visitante]["falta"], ""),
        ("perdida", "Pérdidas", por_equipo[local]["perdida"],
         por_equipo[visitante]["perdida"], ""),
        ("recuperacion", "Recuperaciones",
         por_equipo[local]["recuperacion"],
         por_equipo[visitante]["recuperacion"], ""),
        ("parada", "Paradas", por_equipo[local]["parada"],
         por_equipo[visitante]["parada"], ""),
    ]
    if posesion_estimada:
        comparativa.append((
            "posesion", "Posesión estimada, no medida",
            int(posesion_estimada.get(local) or 0),
            int(posesion_estimada.get(visitante) or 0), "%"))
    comparativa = [
        {"clave": clave, "etiqueta": etiqueta, "local": v_local,
         "visitante": v_visitante, "sufijo": sufijo}
        for clave, etiqueta, v_local, v_visitante, sufijo in comparativa]

    # Momento: acciones registradas por tramo de 15' (sin sustituciones,
    # que no dicen nada del juego) y tiros dentro de cada tramo.
    hay_descuento = any(m.minuto_s >= 90 * 60 for m in marcadores)
    n_tramos = 7 if hay_descuento else 6
    momento = []
    for i in range(n_tramos):
        ini, fin = i * 15 * 60, (i + 1) * 15 * 60
        fila = {"etiqueta": f"{i * 15}–{(i + 1) * 15}'" if i < 6 else "90+'",
                "local": 0, "visitante": 0,
                "local_tiros": 0, "visitante_tiros": 0}
        for m in marcadores:
            if m.tipo == "sustitucion" or not ini <= m.minuto_s < fin:
                if not (i == 6 and m.minuto_s >= ini
                        and m.tipo != "sustitucion"):
                    continue
            lado = "local" if m.equipo == local else "visitante"
            fila[lado] += 1
            if m.tipo in ("gol", "tiro_puerta", "tiro_fuera"):
                fila[f"{lado}_tiros"] += 1
        momento.append(fila)

    eficiencia = {}
    for eq in equipos:
        total, puerta, goles = tiros(eq), a_puerta(eq), por_equipo[eq]["gol"]
        eficiencia[eq] = {
            "tiros": total, "a_puerta": puerta, "goles": goles,
            "conversion": round(100 * goles / total) if total else None,
            "pct_a_puerta": round(100 * puerta / total) if total else None,
        }

    balon_parado = {}
    for eq in equipos:
        zonas_corner, zonas_falta = {}, {}
        for m in marcadores:
            if m.equipo != eq or not m.zona:
                continue
            codigo = m.zona.split(" ")[0]
            if m.tipo == "corner":
                zonas_corner[codigo] = zonas_corner.get(codigo, 0) + 1
            elif m.tipo == "falta":
                zonas_falta[codigo] = zonas_falta.get(codigo, 0) + 1
        balon_parado[eq] = {
            "corners": por_equipo[eq]["corner"],
            "faltas": por_equipo[eq]["falta"],
            "centros": por_equipo[eq]["centro"],
            "zonas_corner": zonas_corner,
            "zonas_falta": zonas_falta,
        }

    disciplina = {}
    for eq in equipos:
        por_tramo = [0] * n_tramos
        for m in marcadores:
            if m.equipo == eq and m.tipo == "falta":
                por_tramo[min(m.minuto_s // (15 * 60), n_tramos - 1)] += 1
        disciplina[eq] = {
            "amarillas": por_equipo[eq]["amarilla"],
            "rojas": por_equipo[eq]["roja"],
            "faltas": por_equipo[eq]["falta"],
            "faltas_por_tramo": por_tramo,
        }

    destacados = {}
    for eq in equipos:
        conteo = {}
        for m in marcadores:
            nombres = []
            if m.jugador:
                nombres.append(m.jugador)
            if m.tipo == "pase" and m.jugador_2:
                nombres.append(m.jugador_2)
            for nombre in nombres:
                if m.equipo != eq:
                    continue
                entrada = conteo.setdefault(
                    nombre, {"jugador": nombre, "acciones": 0, "detalle": {}})
                entrada["acciones"] += 1
                etiqueta = _ETIQUETA_ACCION.get(m.tipo, m.tipo)
                entrada["detalle"][etiqueta] = \
                    entrada["detalle"].get(etiqueta, 0) + 1
        ordenados = sorted(conteo.values(),
                           key=lambda e: (-e["acciones"], e["jugador"]))
        for entrada in ordenados:
            partes = sorted(entrada["detalle"].items(),
                            key=lambda kv: (-kv[1], kv[0]))[:3]
            plurales = {"Gol": "goles", "Tiro a puerta": "tiros a puerta",
                        "Tiro fuera": "tiros fuera", "Córner": "córners",
                        "Falta": "faltas",
                        "Tarjeta amarilla": "tarjetas amarillas",
                        "Tarjeta roja": "tarjetas rojas",
                        "Fuera de juego": "fueras de juego",
                        "Sustitución": "sustituciones", "Parada": "paradas",
                        "Pérdida": "pérdidas",
                        "Recuperación": "recuperaciones", "Pase": "pases",
                        "Centro": "centros"}
            entrada["resumen"] = " · ".join(
                f"{n} {plurales.get(etiqueta, etiqueta.lower())}"
                if n > 1 else etiqueta
                for etiqueta, n in partes)
        destacados[eq] = ordenados[:5]

    goles = {eq: [{"minuto": f"{m.minuto_s // 60}'", "jugador": m.jugador or ""}
                  for m in sorted(marcadores, key=lambda x: x.minuto_s)
                  if m.tipo == "gol" and m.equipo == eq]
             for eq in equipos}

    return {
        "equipos": equipos,
        "marcador": resumen["marcador"],
        "por_equipo": por_equipo,
        "total_marcadores": resumen["total_marcadores"],
        "n_sin_tipo": n_sin_tipo,
        "goles": goles,
        "comparativa": comparativa,
        "momento": momento,
        "eficiencia": eficiencia,
        "balon_parado": balon_parado,
        "disciplina": disciplina,
        "destacados": destacados,
        "clips": lista_clips(eventos),
    }


def exportar_pdf_bytes(datos_partido: dict, eventos: list[dict],
                       posesion_estimada: dict | None = None) -> bytes:
    """Informe PDF presentable (1-2 páginas en un partido normal).

    Marcador, comparativa con barras enfrentadas, momento por tramos,
    eficiencia, balón parado, jugadores destacados y lista de clips.
    Todo desde marcadores manuales; la posesión solo aparece si el
    usuario la introdujo, etiquetada como estimada y no medida.
    Requiere reportlab. Lanza RuntimeError si no está instalado.
    """
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.lib.units import cm
        from reportlab.graphics.shapes import Drawing, Line, Rect, String
        from reportlab.platypus import (Paragraph, SimpleDocTemplate,
                                        Spacer, Table, TableStyle)
    except ImportError as err:
        raise RuntimeError(
            "El informe PDF no está disponible en este equipo.") from err
    from html import escape as _esc

    datos = analitica_partido(eventos, datos_partido, posesion_estimada)
    local, visitante = datos["equipos"]
    azul = colors.HexColor("#1D6FE0")
    gris = colors.HexColor("#64748B")
    oscuro = colors.HexColor("#0B1220")
    ambar = colors.HexColor("#D97706")
    verde = colors.HexColor("#1E9E62")

    estilos = getSampleStyleSheet()
    titulo = ParagraphStyle("mv-titulo", parent=estilos["Normal"],
                            fontName="Helvetica-Bold", fontSize=17,
                            leading=20, textColor=colors.white)
    subtitulo = ParagraphStyle("mv-sub", parent=estilos["Normal"],
                               fontSize=9.5, leading=12,
                               textColor=colors.HexColor("#C7D6EE"))
    seccion = ParagraphStyle("mv-seccion", parent=estilos["Normal"],
                             fontName="Helvetica-Bold", fontSize=11.5,
                             leading=14, textColor=oscuro,
                             spaceBefore=10, spaceAfter=5)
    normal = ParagraphStyle("mv-normal", parent=estilos["Normal"],
                            fontSize=9.5, leading=13, textColor=oscuro)
    pequeno = ParagraphStyle("mv-pequeno", parent=normal, fontSize=8.5,
                             leading=11, textColor=gris)

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=A4, topMargin=1.1 * cm, bottomMargin=1.1 * cm,
        leftMargin=1.4 * cm, rightMargin=1.4 * cm,
        title=f"Informe {local} vs {visitante}", author="Match_view")
    ancho = doc.width

    def goles_texto(eq):
        return " · ".join(
            f"{g['minuto']} {g['jugador']}".strip()
            for g in datos["goles"][eq]) or "Sin goles registrados"

    cabecera = Table([
        [Paragraph(_esc(local), titulo),
         Paragraph(f"{datos['marcador'][local]} – "
                   f"{datos['marcador'][visitante]}",
                   ParagraphStyle("mv-score", parent=titulo, fontSize=30,
                                  leading=32, alignment=1)),
         Paragraph(_esc(visitante), titulo)],
        [Paragraph(_esc(goles_texto(local)), subtitulo),
         Paragraph(_esc(
             f"{datos_partido.get('competicion', '')} · "
             f"{datos_partido.get('descripcion', '')} · "
             f"{_fecha_iso(datos_partido.get('fecha', ''))}"),
             ParagraphStyle("mv-subc", parent=subtitulo, alignment=1)),
         Paragraph(_esc(goles_texto(visitante)), subtitulo)],
    ], colWidths=[ancho * 0.36, ancho * 0.28, ancho * 0.36])
    cabecera.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), oscuro),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, 0), 10),
        ("BOTTOMPADDING", (0, -1), (-1, -1), 10),
        ("ALIGN", (2, 0), (2, -1), "RIGHT"),
        ("ROUNDEDCORNERS", [8, 8, 8, 8]),
    ]))
    piezas = [cabecera,
              Paragraph("Informe del partido · Match_view · Solo marcadores "
                        "puestos a mano", pequeno)]

    # Comparativa con barras enfrentadas dibujadas.
    piezas.append(Paragraph("Comparativa", seccion))
    filas = []
    for fila in datos["comparativa"]:
        v_local, v_vis = fila["local"], fila["visitante"]
        total = v_local + v_vis
        dibujo = Drawing(ancho * 0.52, 13)
        centro = ancho * 0.26
        maximo = ancho * 0.24
        dibujo.add(Rect(0, 3, ancho * 0.52, 7,
                        fillColor=colors.HexColor("#E2E8F0"),
                        strokeColor=None))
        if total:
            dibujo.add(Rect(centro - maximo * v_local / total, 3,
                            maximo * v_local / total, 7,
                            fillColor=azul, strokeColor=None))
            dibujo.add(Rect(centro, 3, maximo * v_vis / total, 7,
                            fillColor=gris, strokeColor=None))
        dibujo.add(Line(centro, 1, centro, 12,
                        strokeColor=colors.white, strokeWidth=1.4))
        filas.append([
            Paragraph(f"<b>{v_local}{fila['sufijo']}</b>",
                      ParagraphStyle("r", parent=normal, alignment=2)),
            dibujo,
            Paragraph(f"<b>{v_vis}{fila['sufijo']}</b>", normal),
            Paragraph(_esc(fila["etiqueta"]), pequeno),
        ])
    tabla = Table(filas, colWidths=[ancho * 0.10, ancho * 0.52,
                                    ancho * 0.10, ancho * 0.28])
    tabla.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
        ("LINEBELOW", (0, 0), (-1, -2), 0.4,
         colors.HexColor("#E2E8F0")),
    ]))
    piezas.append(tabla)
    piezas.append(Paragraph(
        f"Azul: {_esc(local)} · Gris: {_esc(visitante)}. "
        "Tiros a puerta incluye los goles.", pequeno))

    # Momento por tramos de 15'.
    piezas.append(Paragraph("Momento del partido · acciones por tramo",
                            seccion))
    momento = datos["momento"]
    maximo = max([max(f["local"], f["visitante"]) for f in momento] + [1])
    alto = 76
    dibujo = Drawing(ancho, alto + 18)
    paso = ancho / len(momento)
    for i, fila in enumerate(momento):
        x = i * paso + paso * 0.18
        w = paso * 0.28
        for j, (clave, color) in enumerate((("local", azul),
                                            ("visitante", gris))):
            h = alto * fila[clave] / maximo
            dibujo.add(Rect(x + j * (w + 3), 18, w, max(h, 1),
                            fillColor=color, strokeColor=None))
            dibujo.add(String(x + j * (w + 3) + w / 2, 20 + h,
                              str(fila[clave]), fontSize=8,
                              fillColor=oscuro, textAnchor="middle"))
        dibujo.add(String(i * paso + paso / 2, 5, fila["etiqueta"],
                          fontSize=8.5, fillColor=gris,
                          textAnchor="middle"))
    piezas.append(dibujo)

    # Eficiencia, balón parado y disciplina en una tabla legible.
    piezas.append(Paragraph("Eficiencia, balón parado y disciplina",
                            seccion))
    filas = [["", local, visitante]]
    for etiqueta, clave, formato in (
            ("Conversión gol / tiro", "conversion", "%"),
            ("Tiros a puerta", "pct_a_puerta", "%")):
        filas.append([etiqueta] + [
            (f"{datos['eficiencia'][eq][clave]}{formato}"
             if datos["eficiencia"][eq][clave] is not None else "—")
            for eq in datos["equipos"]])
    for etiqueta, bloque, clave in (
            ("Córners", "balon_parado", "corners"),
            ("Faltas", "balon_parado", "faltas"),
            ("Centros", "balon_parado", "centros"),
            ("Amarillas", "disciplina", "amarillas"),
            ("Rojas", "disciplina", "rojas")):
        filas.append([etiqueta] + [datos[bloque][eq][clave]
                                   for eq in datos["equipos"]])
    tabla = Table(
        [[Paragraph(f"<b>{_esc(str(c))}</b>" if i == 0 else _esc(str(c)),
                    normal) for c in fila] for i, fila in enumerate(filas)],
        colWidths=[ancho * 0.44, ancho * 0.28, ancho * 0.28])
    tabla.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EAF1FC")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    piezas.append(tabla)
    piezas.append(Paragraph(
        "Balón parado: solo córners, faltas y centros registrados. "
        "No se afirma el origen de ningún tiro o gol.", pequeno))

    # Jugadores destacados de ambos equipos.
    piezas.append(Paragraph("Jugadores destacados", seccion))
    columnas = []
    for eq in datos["equipos"]:
        lineas = [f"<b>{_esc(eq)}</b>"]
        if datos["destacados"][eq]:
            for jugador in datos["destacados"][eq]:
                lineas.append(
                    f"{_esc(jugador['jugador'])} — "
                    f"{jugador['acciones']} "
                    f"{'acción' if jugador['acciones'] == 1 else 'acciones'}<br/>"
                    f"<font color='#64748B'>{_esc(jugador['resumen'])}</font>")
        else:
            lineas.append("Sin acciones registradas.")
        columnas.append(Paragraph("<br/>".join(lineas), normal))
    tabla = Table([columnas], colWidths=[ancho / 2, ancho / 2])
    tabla.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 7),
        ("BOX", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
        ("INNERGRID", (0, 0), (-1, -1), 0.4,
         colors.HexColor("#CBD5E1")),
    ]))
    piezas.append(tabla)

    # Lista de clips para revisar en la cabina (no son archivos de vídeo).
    piezas.append(Paragraph("Lista de clips por minuto", seccion))
    piezas.append(Paragraph(
        "Abre el vídeo en la pantalla Partido y salta a cada minuto. "
        "El vídeo no sale de tu ordenador.", pequeno))
    filas = [["Minuto", "Acción", "Equipo", "Jugador", "Zona", "Nota"]]
    for clip in datos["clips"]:
        jugador = clip["jugador"]
        if clip["receptor"]:
            jugador = f"{jugador} → {clip['receptor']}".strip(" →")
        filas.append([clip["minuto"], clip["accion"], clip["equipo"],
                      jugador, clip["zona"].split(" ")[0], clip["nota"]])
    if len(filas) == 1:
        filas.append(["—", "Sin marcadores", "", "", "", ""])
    cabecera_clips = ParagraphStyle(
        "mv-clips-head", parent=pequeno, fontName="Helvetica-Bold",
        textColor=colors.white)
    tabla = Table(
        [[Paragraph(_esc(str(c)),
                    cabecera_clips if i == 0 else pequeno) for c in fila]
         for i, fila in enumerate(filas)],
        colWidths=[ancho * 0.10, ancho * 0.17, ancho * 0.23,
                   ancho * 0.32, ancho * 0.08, ancho * 0.10],
        repeatRows=1)
    tabla.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), oscuro),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#CBD5E1")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1),
         [colors.white, colors.HexColor("#F1F5F9")]),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 1.8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1.8),
    ]))
    piezas.append(tabla)
    doc.build(piezas)
    return buffer.getvalue()
