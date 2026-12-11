"""Tests de manual_reports.py: analítica, informe y guardado local.

Solo stdlib + manual_events/manual_reports: no importan match.py ni
Streamlit. El test de PDF se salta si reportlab no está instalado.
"""
import csv
import io
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

import manual_reports
from manual_events import crear_marcador

LOCAL = "C.A. Cirbonero"
VISITANTE = "C.A. Milagros"
EQUIPOS = [LOCAL, VISITANTE]

CONVOCATORIA = {
    LOCAL: ["#9 Delantero Local", "#1 Portero Local"],
    VISITANTE: ["#10 Delantero Visitante", "#7 Extremo Visitante"],
}


def datos_partido():
    return {
        "temporada": "2026/2027",
        "competicion": "Regional Preferente Navarra",
        "fecha": date(2026, 12, 13),
        "descripcion": "Jornada 12",
        "eq_local": LOCAL,
        "eq_visitante": VISITANTE,
        "xi_local": [{"dorsal": 9, "nombre": "Delantero Local", "pos": "DEL"}],
        "sup_local": [],
        "xi_visitante": [{"dorsal": 10, "nombre": "Delantero Visitante", "pos": "DEL"}],
        "sup_visitante": [],
    }


def eventos_todos_los_tipos():
    """Un evento de cada uno de los 14 tipos, como dicts de la tabla."""
    hechos = [
        ("gol", LOCAL, "10:00", "#9 Delantero Local", None),
        ("tiro_puerta", LOCAL, "12:00", "#9 Delantero Local", None),
        ("tiro_fuera", VISITANTE, "15:00", "#10 Delantero Visitante", None),
        ("corner", LOCAL, "20:00", None, None),
        ("falta", VISITANTE, "22:00", None, None),
        ("amarilla", VISITANTE, "30:00", "#7 Extremo Visitante", None),
        ("roja", LOCAL, "55:00", "#9 Delantero Local", None),
        ("fuera_juego", VISITANTE, "60:00", "#10 Delantero Visitante", None),
        ("sustitucion", LOCAL, "65:00", "#9 Delantero Local", "#1 Portero Local"),
        ("parada", LOCAL, "70:00", "#1 Portero Local", None),
        ("perdida", VISITANTE, "75:00", None, None),
        ("recuperacion", LOCAL, "80:00", None, None),
        ("pase", LOCAL, "85:00", "#9 Delantero Local", "#1 Portero Local"),
        ("centro", VISITANTE, "88:00", None, None),
    ]
    eventos = []
    for i, (tipo, eq, minuto, jug, jug2) in enumerate(hechos, start=1):
        m = crear_marcador(tipo, eq, minuto, EQUIPOS, CONVOCATORIA,
                           periodo="1ª Parte" if minuto < "45:00" else "2ª Parte",
                           jugador=jug, jugador_2=jug2, zona="Z5 - Medio Centro",
                           id=i, tiempo_video_s=600 + i)
        d = m.a_dict()
        d.update({"Temporada": "2026/2027",
                  "Competicion": "Regional Preferente Navarra",
                  "Fecha": "2026-12-13", "Descripcion": "Jornada 12"})
        eventos.append(d)
    return eventos


class TestDatosPartido(unittest.TestCase):
    def test_csv_tiene_exactamente_las_columnas_historicas(self):
        texto = manual_reports.eventos_a_csv_text(eventos_todos_los_tipos(),
                                                  datos_partido())
        filas = list(csv.DictReader(io.StringIO(texto)))
        self.assertEqual(list(filas[0].keys()),
                         manual_reports.COLUMNAS_DATOS_PARTIDO)
        self.assertEqual(len(filas), 14)

    def test_csv_sin_eventos_solo_cabecera(self):
        texto = manual_reports.eventos_a_csv_text([], datos_partido())
        filas = list(csv.DictReader(io.StringIO(texto)))
        self.assertEqual(filas, [])
        self.assertIn("ID,Temporada,Competicion", texto)

    def test_csv_no_incluye_campos_nuevos(self):
        texto = manual_reports.eventos_a_csv_text(eventos_todos_los_tipos(),
                                                  datos_partido())
        self.assertNotIn("Tiempo_video_s", texto)
        self.assertNotIn("Minuto_s", texto)
        self.assertNotIn("Origen", texto)

    def test_csv_completa_campos_desde_datos_partido(self):
        eventos = [{"ID": 1, "Periodo": "1ª Parte", "Minuto": "05:00",
                    "Equipo": LOCAL, "Zona": "Z8 - Ataque Centro",
                    "Evento": "Tiro", "Detalle": "Gol",
                    "Jugador": "#9 Delantero Local", "Receptor": ""}]
        texto = manual_reports.eventos_a_csv_text(eventos, datos_partido())
        fila = list(csv.DictReader(io.StringIO(texto)))[0]
        self.assertEqual(fila["Temporada"], "2026/2027")
        self.assertEqual(fila["Fecha"], "2026-12-13")
        self.assertEqual(fila["Descripcion"], "Jornada 12")


class TestJsonRoundTrip(unittest.TestCase):
    def test_json_round_trip_con_todos_los_tipos(self):
        eventos = eventos_todos_los_tipos()
        texto = manual_reports.partido_a_json(
            datos_partido(), eventos,
            posesion_estimada={LOCAL: 55, VISITANTE: 45})
        datos = json.loads(texto)
        self.assertEqual(len(datos["eventos"]), 14)
        self.assertEqual(datos["posesion_estimada"], {LOCAL: 55, VISITANTE: 45})
        self.assertEqual(datos["posesion_etiqueta"],
                         manual_reports.POSESION_ETIQUETA)
        # Los campos nuevos de vídeo sí van en el JSON.
        self.assertEqual(datos["eventos"][0]["Tiempo_video_s"], 601)
        self.assertEqual(datos["eventos"][0]["Origen"], "manual")

    def test_json_sin_posesion_etiqueta_none(self):
        datos = json.loads(manual_reports.partido_a_json(
            datos_partido(), []))
        self.assertIsNone(datos["posesion_estimada"])
        self.assertIsNone(datos["posesion_etiqueta"])

    def test_resumen_desde_eventos_cuenta_los_14_tipos(self):
        resumen = manual_reports._resumen_para_export(
            datos_partido(), eventos_todos_los_tipos())
        self.assertEqual(resumen["marcador"], {LOCAL: 1, VISITANTE: 0})
        self.assertEqual(resumen["por_equipo"][LOCAL]["corner"], 1)
        self.assertEqual(resumen["por_equipo"][VISITANTE]["amarilla"], 1)
        self.assertEqual(resumen["por_equipo"][LOCAL]["roja"], 1)
        self.assertEqual(resumen["por_equipo"][LOCAL]["parada"], 1)
        self.assertEqual(resumen["total_marcadores"], 14)
        self.assertIsNone(resumen["posesion"])  # nunca calculada
        self.assertEqual(resumen["n_sin_tipo"], 0)

    def test_eventos_antiguos_sin_tipo_no_rompen_el_resumen(self):
        eventos = eventos_todos_los_tipos() + [
            {"ID": 99, "Periodo": "1ª Parte", "Minuto": "33:00",
             "Equipo": LOCAL, "Zona": "Z5 - Medio Centro",
             "Evento": "Disciplina", "Detalle": "Tarjeta",
             "Jugador": "", "Receptor": ""},
            {"ID": 100, "Periodo": "1ª Parte", "Minuto": "40:00",
             "Equipo": LOCAL, "Zona": "Z5 - Medio Centro",
             "Evento": "Ataque", "Detalle": "Posicional",
             "Jugador": "", "Receptor": ""},
        ]
        marcadores, n_sin_tipo = manual_reports.marcadores_desde_eventos(
            eventos, EQUIPOS)
        self.assertEqual(len(marcadores), 14)
        self.assertEqual(n_sin_tipo, 2)


class TestGuardadoLocal(unittest.TestCase):
    def test_nombre_archivo(self):
        self.assertEqual(
            manual_reports.nombre_archivo_partido(
                "2026-12-13", LOCAL, VISITANTE, "Jornada 12"),
            "2026-12-13_CA_Cirbonero-vs-CA_Milagros_J12.json")

    def test_json_acepta_tipos_numpy_del_data_editor(self):
        import numpy as np
        eventos = eventos_todos_los_tipos()
        eventos[0]["ID"] = np.int64(1)
        eventos[0]["Nota"] = float("nan")  # celda vacía del data_editor
        datos = json.loads(manual_reports.partido_a_json(
            datos_partido(), eventos))
        self.assertEqual(datos["eventos"][0]["ID"], 1)
        self.assertIsNone(datos["eventos"][0]["Nota"])

    def test_guardar_y_cargar_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = manual_reports.guardar_partido(
                Path(tmp) / "partidos", datos_partido(),
                eventos_todos_los_tipos(),
                posesion_estimada={LOCAL: 55, VISITANTE: 45})
            self.assertTrue(ruta.is_file())
            self.assertEqual(ruta.name,
                             "2026-12-13_CA_Cirbonero-vs-CA_Milagros_J12.json")
            dp, eventos, posesion = manual_reports.partido_a_sesion(
                manual_reports.cargar_partido(ruta))
            self.assertEqual(dp["eq_local"], LOCAL)
            self.assertEqual(dp["fecha"], date(2026, 12, 13))
            self.assertEqual(len(eventos), 14)
            self.assertEqual(posesion, {LOCAL: 55, VISITANTE: 45})
            # Guardar el MISMO partido otra vez actualiza sin error.
            ruta2 = manual_reports.guardar_partido(
                Path(tmp) / "partidos", datos_partido(), [])
            self.assertEqual(ruta, ruta2)
            self.assertEqual(len(manual_reports.cargar_partido(ruta)["eventos"]), 0)

    def test_cargar_partido_antiguo_ignora_video_ruta(self):
        # JSON de una versión con ruta local de vídeo: se carga igual
        # y el campo desaparece de la sesión.
        datos = {"datos_partido": {**datos_partido(),
                                   "fecha": "2026-12-13",
                                   "video_ruta": r"C:\Videos\partido.mp4"},
                 "eventos": []}
        dp, eventos, _ = manual_reports.partido_a_sesion(datos)
        self.assertNotIn("video_ruta", dp)
        self.assertEqual(dp["eq_local"], LOCAL)
        self.assertEqual(eventos, [])

    def test_no_sobrescribir_otro_partido(self):
        with tempfile.TemporaryDirectory() as tmp:
            carpeta = Path(tmp) / "partidos"
            manual_reports.guardar_partido(carpeta, datos_partido(), [])
            # Mismo nombre de archivo pero otro partido_id: se corrompe el
            # archivo a mano para simular que pertenece a otro partido.
            ruta = next(carpeta.glob("*.json"))
            datos = json.loads(ruta.read_text(encoding="utf-8"))
            datos["partido_id"] = "OTRO_PARTIDO"
            ruta.write_text(json.dumps(datos), encoding="utf-8")
            with self.assertRaises(FileExistsError):
                manual_reports.guardar_partido(carpeta, datos_partido(), [])

    def test_listar_partidos_guardados(self):
        with tempfile.TemporaryDirectory() as tmp:
            carpeta = Path(tmp) / "partidos"
            self.assertEqual(manual_reports.listar_partidos_guardados(carpeta), [])
            manual_reports.guardar_partido(carpeta, datos_partido(),
                                           eventos_todos_los_tipos())
            dp2 = datos_partido()
            dp2["descripcion"] = "Jornada 13"
            dp2["fecha"] = date(2026, 12, 20)
            manual_reports.guardar_partido(carpeta, dp2, [])
            lista = manual_reports.listar_partidos_guardados(carpeta)
            self.assertEqual(len(lista), 2)
            self.assertEqual(lista[0]["n_eventos"], 14)
            self.assertEqual(lista[1]["n_eventos"], 0)

    def test_cargar_json_invalido_lanza_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "mal.json"
            ruta.write_text('{"hola": 1}', encoding="utf-8")
            with self.assertRaises(ValueError):
                manual_reports.cargar_partido(ruta)


class TestAnaliticaResultados(unittest.TestCase):
    def test_comparativa_momento_y_eficiencia(self):
        datos = manual_reports.analitica_partido(
            eventos_todos_los_tipos(), datos_partido(),
            posesion_estimada={LOCAL: 55, VISITANTE: 45})
        self.assertEqual(datos["marcador"], {LOCAL: 1, VISITANTE: 0})
        comparativa = {f["clave"]: f for f in datos["comparativa"]}
        # Tiros = gol + a puerta + fuera; a puerta incluye el gol.
        self.assertEqual(comparativa["tiros"]["local"], 2)
        self.assertEqual(comparativa["tiros_puerta"]["local"], 2)
        self.assertEqual(comparativa["posesion"]["etiqueta"],
                         "Posesión estimada, no medida")
        self.assertEqual(len(datos["momento"]), 6)
        self.assertEqual(sum(f["local"] + f["visitante"]
                             for f in datos["momento"]), 13)  # sin sustitución
        self.assertEqual(datos["eficiencia"][LOCAL]["conversion"], 50)
        self.assertEqual(datos["eficiencia"][LOCAL]["pct_a_puerta"], 100)
        self.assertEqual(datos["balon_parado"][LOCAL]["corners"], 1)
        self.assertEqual(datos["disciplina"][VISITANTE]["amarillas"], 1)

    def test_sin_posesion_no_aparece_en_comparativa(self):
        datos = manual_reports.analitica_partido(
            eventos_todos_los_tipos(), datos_partido())
        self.assertNotIn("posesion",
                         {f["clave"] for f in datos["comparativa"]})

    def test_destacados_y_goles(self):
        datos = manual_reports.analitica_partido(
            eventos_todos_los_tipos(), datos_partido())
        self.assertEqual(datos["goles"][LOCAL][0]["minuto"], "10'")
        self.assertTrue(datos["destacados"][LOCAL])
        self.assertGreaterEqual(
            datos["destacados"][LOCAL][0]["acciones"],
            datos["destacados"][LOCAL][-1]["acciones"])

    def test_lista_clips_ordenada_y_texto_simple(self):
        eventos = list(reversed(eventos_todos_los_tipos()))
        clips = manual_reports.lista_clips(eventos)
        self.assertEqual([c["minuto"] for c in clips],
                         sorted(c["minuto"] for c in clips))
        self.assertEqual(clips[0]["accion"], "Gol")
        texto = manual_reports.clips_a_texto(eventos, datos_partido())
        self.assertIn("Lista de clips", texto)
        self.assertIn("10:00 · Gol", texto)
        self.assertNotIn("None", texto)


class TestInformePdf(unittest.TestCase):
    @unittest.skipUnless(
        __import__("importlib.util", fromlist=["util"]).find_spec("reportlab")
        is not None, "reportlab no instalado en este equipo")
    def test_pdf_se_genera_con_analitica(self):
        datos = manual_reports.exportar_pdf_bytes(
            datos_partido(), eventos_todos_los_tipos(),
            posesion_estimada={LOCAL: 55, VISITANTE: 45})
        self.assertTrue(datos[:4] == b"%PDF")
        self.assertGreater(len(datos), 3000)

    def test_pdf_sin_libreria_avisa_sin_romper(self):
        import importlib.util
        if importlib.util.find_spec("reportlab") is not None:
            self.skipTest("reportlab sí instalado; el aviso no aplica")
        with self.assertRaises(RuntimeError):
            manual_reports.exportar_pdf_bytes(datos_partido(), [])


if __name__ == "__main__":
    unittest.main()
