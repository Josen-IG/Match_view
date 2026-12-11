"""Exportación y guardado local de partidos MANUALES de Match_view.

Sin YOLO, sin tracking, sin modelos: todo sale de los marcadores que
pone un usuario (``manual_events.py``) y de los datos del partido.

Contenido:
- CSV para Power BI con EXACTAMENTE las mismas columnas que usaba
  ``match.py`` (ID, Temporada, Competicion, Fecha, Descripcion,
  Periodo, Minuto, Equipo, Zona, Evento, Detalle, Jugador, Receptor),
  para no romper los informes existentes. Los campos nuevos
  (Minuto_s, Tiempo_video_s, Nota, Origen) van en el JSON, no en el CSV.
- JSON del partido (para guardar/cargar y reabrirlo).
- Excel (Eventos / Resumen / Alineaciones) y PDF (marcador, conteos,
  timeline) — solo si XlsxWriter / reportlab están instalados.
- Guardado local en ``partidos/YYYY-MM-DD_Local_vs_Visitante_Jnn.json``.

Posesión: NO se calcula aquí. Si el usuario introduce una posesión
estimada, se guarda con la etiqueta "estimada por el usuario, no
medida" y se muestra así en el PDF/Excel.

Solo stdlib salvo los exports opcionales (XlsxWriter, reportlab).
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

# Columnas del CSV histórico para Power BI: no se tocan.
COLUMNAS_CSV_POWERBI = [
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
    """CSV de eventos con EXACTAMENTE las columnas de Power BI.

    Los eventos ya traen Temporada/Competicion/Fecha/Descripcion en la
    tabla de la app; si falta alguno, se completa desde datos_partido.
    Los campos nuevos (Minuto_s, Tiempo_video_s, Nota, Origen) NO van
    en este CSV: van en el JSON del partido.
    """
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=COLUMNAS_CSV_POWERBI,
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


def exportar_excel_bytes(datos_partido: dict, eventos: list[dict],
                         posesion_estimada: dict | None = None) -> bytes:
    """Excel con hojas Eventos / Resumen / Alineaciones.

    Requiere XlsxWriter. Lanza RuntimeError si no está instalado.
    """
    try:
        import xlsxwriter
    except ImportError as err:
        raise RuntimeError(
            "Excel no disponible: instala XlsxWriter (requirements.txt).") from err
    resumen = _resumen_para_export(datos_partido, eventos)
    local, visitante = (datos_partido.get("eq_local", "?"),
                        datos_partido.get("eq_visitante", "?"))
    buffer = io.BytesIO()
    libro = xlsxwriter.Workbook(buffer, {"in_memory": True})
    hoja_ev = libro.add_worksheet("Eventos")
    for col, nombre in enumerate(COLUMNAS_CSV_POWERBI):
        hoja_ev.write(0, col, nombre)
    for fila, ev in enumerate(eventos, start=1):
        ev = _limpiar_dict(dict(ev))
        for col, nombre in enumerate(COLUMNAS_CSV_POWERBI):
            hoja_ev.write(fila, col, _texto(ev.get(nombre)))
    hoja_res = libro.add_worksheet("Resumen")
    hoja_res.write(0, 0, f"{local} {resumen['marcador'][local]} - "
                         f"{resumen['marcador'][visitante]} {visitante}")
    hoja_res.write(1, 0, "Tipo")
    hoja_res.write(1, 1, local)
    hoja_res.write(1, 2, visitante)
    etiquetas = {"gol": "Goles", "tiro_puerta": "Tiros a puerta",
                 "tiro_fuera": "Tiros fuera", "corner": "Córners",
                 "falta": "Faltas", "amarilla": "Amarillas", "roja": "Rojas",
                 "fuera_juego": "Fueras de juego",
                 "sustitucion": "Sustituciones", "parada": "Paradas",
                 "perdida": "Pérdidas", "recuperacion": "Recuperaciones",
                 "pase": "Pases", "centro": "Centros"}
    for i, (tipo, etiqueta) in enumerate(etiquetas.items(), start=2):
        hoja_res.write(i, 0, etiqueta)
        hoja_res.write(i, 1, resumen["por_equipo"][local][tipo])
        hoja_res.write(i, 2, resumen["por_equipo"][visitante][tipo])
    fila_pos = 2 + len(etiquetas) + 1
    if posesion_estimada:
        hoja_res.write(fila_pos, 0,
                       f"Posesión ({POSESION_ETIQUETA}): "
                       f"{local} {posesion_estimada.get(local)}% - "
                       f"{visitante} {posesion_estimada.get(visitante)}%")
    else:
        hoja_res.write(fila_pos, 0, "Posesión: no introducida (no se calcula).")
    hoja_al = libro.add_worksheet("Alineaciones")
    hoja_al.write(0, 0, "Equipo")
    hoja_al.write(0, 1, "Dorsal")
    hoja_al.write(0, 2, "Nombre")
    hoja_al.write(0, 3, "Posición")
    hoja_al.write(0, 4, "Titular/Suplente")
    fila = 1
    for clave_eq, clave_xi, clave_sup in (
            ("eq_local", "xi_local", "sup_local"),
            ("eq_visitante", "xi_visitante", "sup_visitante")):
        equipo = datos_partido.get(clave_eq, "?")
        for rol, clave in (("Titular", clave_xi), ("Suplente", clave_sup)):
            for jug in datos_partido.get(clave) or []:
                hoja_al.write(fila, 0, equipo)
                hoja_al.write(fila, 1, jug.get("dorsal", ""))
                hoja_al.write(fila, 2, jug.get("nombre", ""))
                hoja_al.write(fila, 3, jug.get("pos", ""))
                hoja_al.write(fila, 4, rol)
                fila += 1
    libro.close()
    return buffer.getvalue()


def exportar_pdf_bytes(datos_partido: dict, eventos: list[dict],
                       posesion_estimada: dict | None = None) -> bytes:
    """PDF del partido: marcador, conteos por tipo y timeline.

    Requiere reportlab. Lanza RuntimeError si no está instalado.
    """
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.units import cm
        from reportlab.platypus import (Paragraph, SimpleDocTemplate,
                                        Spacer, Table, TableStyle)
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.lib import colors
    except ImportError as err:
        raise RuntimeError(
            "PDF no disponible: instala reportlab (requirements.txt).") from err
    resumen = _resumen_para_export(datos_partido, eventos)
    local, visitante = (datos_partido.get("eq_local", "?"),
                        datos_partido.get("eq_visitante", "?"))
    buffer = io.BytesIO()
    estilos = getSampleStyleSheet()
    doc = SimpleDocTemplate(buffer, pagesize=A4, topMargin=1.5 * cm,
                            bottomMargin=1.5 * cm)
    piezas = [
        Paragraph(f"Match View (manual) — {local} vs {visitante}",
                  estilos["Title"]),
        Paragraph(f"{datos_partido.get('competicion', '')} · "
                  f"{datos_partido.get('descripcion', '')} · "
                  f"{_fecha_iso(datos_partido.get('fecha', ''))}",
                  estilos["Normal"]),
        Spacer(1, 0.4 * cm),
        Paragraph(f"Resultado (manual): {local} "
                  f"{resumen['marcador'][local]} - "
                  f"{resumen['marcador'][visitante]} {visitante}",
                  estilos["Heading2"]),
    ]
    if posesion_estimada:
        piezas.append(Paragraph(
            f"Posesión ({POSESION_ETIQUETA}): {local} "
            f"{posesion_estimada.get(local)}% - {visitante} "
            f"{posesion_estimada.get(visitante)}%",
            estilos["Normal"]))
    else:
        piezas.append(Paragraph(
            "Posesión: no introducida (no se calcula desde marcadores).",
            estilos["Normal"]))
    etiquetas = {"gol": "Goles", "tiro_puerta": "Tiros a puerta",
                 "tiro_fuera": "Tiros fuera", "corner": "Córners",
                 "falta": "Faltas", "amarilla": "Amarillas", "roja": "Rojas",
                 "fuera_juego": "Fueras de juego",
                 "sustitucion": "Sustituciones", "parada": "Paradas",
                 "perdida": "Pérdidas", "recuperacion": "Recuperaciones",
                 "pase": "Pases", "centro": "Centros"}
    tabla = [["Tipo", local, visitante]]
    for tipo, etiqueta in etiquetas.items():
        tabla.append([etiqueta, resumen["por_equipo"][local][tipo],
                      resumen["por_equipo"][visitante][tipo]])
    piezas += [Spacer(1, 0.4 * cm),
               Paragraph("Conteos por tipo (solo marcadores manuales)",
                         estilos["Heading2"]),
               Table(tabla, colWidths=[7 * cm, 4 * cm, 4 * cm],
                     style=TableStyle([
                         ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                         ("GRID", (0, 0), (-1, -1), 0.5, colors.grey)]))]
    piezas += [Spacer(1, 0.4 * cm),
               Paragraph("Timeline (orden cronológico)", estilos["Heading2"])]
    timeline = [["Minuto", "Equipo", "Evento", "Detalle", "Jugador", "Zona"]]
    for ev in resumen["timeline"]:
        timeline.append([ev.get("Minuto", ""), ev.get("Equipo", ""),
                         ev.get("Evento", ""), ev.get("Detalle", ""),
                         _texto(ev.get("Jugador")),
                         _texto(ev.get("Zona"))])
    piezas.append(Table(
        timeline, colWidths=[2 * cm, 3.5 * cm, 2.5 * cm, 2.5 * cm,
                             3 * cm, 2.5 * cm],
        style=TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                          ("GRID", (0, 0), (-1, -1), 0.5, colors.grey)])))
    doc.build(piezas)
    return buffer.getvalue()
