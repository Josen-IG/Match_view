"""Tests del esqueleto manual (sin YOLO, sin Streamlit, solo stdlib)."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from manual_events import (  # noqa: E402
    TIPOS, crear_marcador, contar_por_tipo, goles_por_equipo,
    mmss_a_segundos, resumen_partido, segundos_a_mmss, validar_marcador,
    Marcador,
)

EQUIPOS = ["C.A. Cirbonero \"B\"", "C.D. Milagres"]
CONVOCATORIA = {
    "C.A. Cirbonero \"B\"": ["#9 Iker", "#10 Ander"],
    "C.D. Milagres": ["#7 Marcos", "#11 Jon"],
}


class TestMinuto(unittest.TestCase):
    def test_mmss_a_segundos(self):
        self.assertEqual(mmss_a_segundos("47:30"), 2850)
        self.assertEqual(mmss_a_segundos("00:00"), 0)
        self.assertEqual(mmss_a_segundos("120:00"), 7200)

    def test_minuto_invalido(self):
        for malo in ["47", "47:60", "abc", "-1:00", "121:00", ""]:
            with self.assertRaises(ValueError, msg=malo):
                mmss_a_segundos(malo)

    def test_segundos_a_mmss(self):
        self.assertEqual(segundos_a_mmss(2850), "47:30")


class TestValidacion(unittest.TestCase):
    def test_gol_valido(self):
        m = crear_marcador("gol", EQUIPOS[0], "23:15", EQUIPOS,
                           jugador="#9 Iker", zona="Z8 - Ataque Centro",
                           convocatoria=CONVOCATORIA)
        self.assertEqual(m.a_dict()["Evento"], "Tiro")
        self.assertEqual(m.a_dict()["Detalle"], "Gol")
        self.assertEqual(m.a_dict()["Origen"], "manual")

    def test_tipo_desconocido(self):
        with self.assertRaises(ValueError):
            crear_marcador("hat-trick", EQUIPOS[0], "10:00", EQUIPOS)

    def test_equipo_no_valido(self):
        with self.assertRaises(ValueError):
            crear_marcador("gol", "Real Madrid", "10:00", EQUIPOS,
                           jugador="#9 Iker")

    def test_gol_sin_jugador_rechazado(self):
        with self.assertRaises(ValueError):
            crear_marcador("gol", EQUIPOS[0], "10:00", EQUIPOS)

    def test_corner_sin_jugador_vale(self):
        m = crear_marcador("corner", EQUIPOS[1], "55:00", EQUIPOS)
        self.assertEqual(m.a_dict()["Detalle"], "Córner")

    def test_jugador_fuera_de_convocatoria(self):
        with self.assertRaises(ValueError):
            crear_marcador("gol", EQUIPOS[0], "10:00", EQUIPOS,
                           jugador="#7 Marcos", convocatoria=CONVOCATORIA)

    def test_sustitucion_exige_entra_y_distintos(self):
        with self.assertRaises(ValueError):  # sin jugador_2
            crear_marcador("sustitucion", EQUIPOS[0], "60:00", EQUIPOS,
                           jugador="#10 Ander")
        with self.assertRaises(ValueError):  # mismo jugador
            crear_marcador("sustitucion", EQUIPOS[0], "60:00", EQUIPOS,
                           jugador="#10 Ander", jugador_2="#10 Ander")
        m = crear_marcador("sustitucion", EQUIPOS[0], "60:00", EQUIPOS,
                           jugador="#10 Ander", jugador_2="#9 Iker")
        self.assertEqual(m.a_dict()["Evento"], "Sustitución")

    def test_zona_invalida_y_nota_larga(self):
        m = Marcador(tipo="falta", equipo=EQUIPOS[0], minuto="30:00",
                     zona="Z10", nota="x" * 281)
        errores = validar_marcador(m, EQUIPOS)
        self.assertEqual(len(errores), 2)

    def test_tiempo_video_negativo_rechazado(self):
        m = Marcador(tipo="gol", equipo=EQUIPOS[0], minuto="10:00",
                     jugador="#9 Iker", tiempo_video_s=-5)
        self.assertTrue(validar_marcador(m, EQUIPOS))

    def test_tiempo_video_opcional(self):
        m = crear_marcador("gol", EQUIPOS[0], "10:00", EQUIPOS,
                           jugador="#9 Iker", tiempo_video_s=612)
        self.assertEqual(m.a_dict()["Tiempo_video_s"], 612)


class TestResumen(unittest.TestCase):
    def test_marcador_y_conteos_solo_manuales(self):
        eventos = [
            crear_marcador("gol", EQUIPOS[0], "23:15", EQUIPOS,
                           jugador="#9 Iker"),
            crear_marcador("tiro_fuera", EQUIPOS[0], "30:00", EQUIPOS,
                           jugador="#10 Ander"),
            crear_marcador("corner", EQUIPOS[1], "55:00", EQUIPOS),
            crear_marcador("amarilla", EQUIPOS[1], "70:00", EQUIPOS,
                           jugador="#7 Marcos"),
        ]
        self.assertEqual(goles_por_equipo(eventos), {EQUIPOS[0]: 1})
        resumen = resumen_partido(eventos, EQUIPOS)
        self.assertEqual(resumen["marcador"],
                         {EQUIPOS[0]: 1, EQUIPOS[1]: 0})
        self.assertEqual(resumen["por_equipo"][EQUIPOS[0]]["tiro_fuera"], 1)
        self.assertEqual(resumen["por_equipo"][EQUIPOS[1]]["amarilla"], 1)
        self.assertIsNone(resumen["posesion"])  # nunca inventada
        self.assertEqual([d["Minuto"] for d in resumen["timeline"]],
                         ["23:15", "30:00", "55:00", "70:00"])
        self.assertEqual(len(TIPOS), 14)  # 12 pedidas + pase y centro opcionales

    def test_sin_eventos_marcador_cero(self):
        resumen = resumen_partido([], EQUIPOS)
        self.assertEqual(resumen["marcador"], {EQUIPOS[0]: 0, EQUIPOS[1]: 0})


if __name__ == "__main__":
    unittest.main()
