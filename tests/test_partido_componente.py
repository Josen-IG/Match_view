"""Tests de la lógica pura que procesa eventos del componente HTML.

El frontend partido_html/index.html manda dicts a Python; aquí se prueba
que normalizar_evento_componente acepta lo válido, rechaza lo inválido y
que un nonce repetido no se procesa dos veces. Sin Streamlit ni navegador.
"""

import unittest

from manual_events import normalizar_evento_componente, registrar_nonce


def _marcar(**cambios):
    payload = {
        "accion": "marcar",
        "nonce": "n-1",
        "tipo": "gol",
        "equipo": "C.A. Cirbonero \"B\"",
        "periodo": "1ª Parte",
        "minuto": "10:00",
        "tiempo_video_s": 750.4,
        "saque_s": 150,
        "zona": "Z8 - Ataque Centro",
        "jugador": "#9 Delantero",
        "jugador_2": None,
        "detalle": None,
        "nota": "de cabeza",
        "reemplazar_id": None,
    }
    payload.update(cambios)
    return payload


class NormalizarEventoComponenteTests(unittest.TestCase):
    def test_marcar_valido_guarda_tiempo_de_video(self):
        evento = normalizar_evento_componente(_marcar())
        self.assertEqual(evento["accion"], "marcar")
        self.assertEqual(evento["tipo"], "gol")
        self.assertEqual(evento["minuto"], "10:00")
        # currentTime llega como float y se guarda como segundo entero.
        self.assertEqual(evento["tiempo_video_s"], 750)
        self.assertEqual(evento["saque_s"], 150)
        self.assertEqual(evento["jugador"], "#9 Delantero")
        self.assertIsNone(evento["reemplazar_id"])

    def test_marcar_sin_tiempo_de_video(self):
        evento = normalizar_evento_componente(
            _marcar(tiempo_video_s=None, saque_s=None))
        self.assertIsNone(evento["tiempo_video_s"])
        self.assertIsNone(evento["saque_s"])

    def test_fuente_cronometro_no_guarda_tiempo_de_video(self):
        # Aunque el frontend mandara tiempo de vídeo, con fuente
        # cronómetro el marcador guarda solo el minuto del cronómetro.
        evento = normalizar_evento_componente(
            _marcar(fuente="cronometro", minuto="32:10"))
        self.assertEqual(evento["fuente"], "cronometro")
        self.assertEqual(evento["minuto"], "32:10")
        self.assertIsNone(evento["tiempo_video_s"])

    def test_fuente_video_y_sin_fuente(self):
        self.assertEqual(
            normalizar_evento_componente(_marcar(fuente="video"))["fuente"],
            "video")
        # Payloads de versiones anteriores sin fuente: se asume vídeo.
        self.assertEqual(
            normalizar_evento_componente(_marcar())["fuente"], "video")
        with self.assertRaises(ValueError):
            normalizar_evento_componente(_marcar(fuente="reloj"))

    def test_editar_lleva_reemplazar_id(self):
        evento = normalizar_evento_componente(_marcar(reemplazar_id=7))
        self.assertEqual(evento["reemplazar_id"], 7)

    def test_tipo_invalido_se_rechaza(self):
        with self.assertRaises(ValueError):
            normalizar_evento_componente(_marcar(tipo="penalti"))

    def test_accion_desconocida_se_rechaza(self):
        with self.assertRaises(ValueError):
            normalizar_evento_componente({"accion": "detectar", "nonce": "x"})

    def test_sin_nonce_se_rechaza(self):
        with self.assertRaises(ValueError):
            normalizar_evento_componente(_marcar(nonce=""))

    def test_minuto_invalido_se_rechaza(self):
        with self.assertRaises(ValueError):
            normalizar_evento_componente(_marcar(minuto="10:75"))
        with self.assertRaises(ValueError):
            normalizar_evento_componente(_marcar(minuto="121:00"))

    def test_tiempo_de_video_negativo_se_rechaza(self):
        with self.assertRaises(ValueError):
            normalizar_evento_componente(_marcar(tiempo_video_s=-3))

    def test_zona_invalida_se_rechaza(self):
        with self.assertRaises(ValueError):
            normalizar_evento_componente(_marcar(zona="Z10 - Fuera"))

    def test_fallido_solo_para_pase(self):
        with self.assertRaises(ValueError):
            normalizar_evento_componente(_marcar(detalle="Fallido"))
        evento = normalizar_evento_componente(
            _marcar(tipo="pase", detalle="Fallido",
                    jugador_2="#7 Extremo"))
        self.assertEqual(evento["detalle"], "Fallido")

    def test_borrar_y_deshacer(self):
        self.assertEqual(
            normalizar_evento_componente(
                {"accion": "borrar", "nonce": "n-2", "id": 3}),
            {"accion": "borrar", "nonce": "n-2", "id": 3})
        self.assertEqual(
            normalizar_evento_componente(
                {"accion": "deshacer", "nonce": "n-3"}),
            {"accion": "deshacer", "nonce": "n-3"})
        with self.assertRaises(ValueError):
            normalizar_evento_componente(
                {"accion": "borrar", "nonce": "n-4", "id": 0})


class RegistrarNonceTests(unittest.TestCase):
    def test_nonce_repetido_no_se_procesa_dos_veces(self):
        procesados = []
        self.assertTrue(registrar_nonce("abc", procesados))
        self.assertFalse(registrar_nonce("abc", procesados))
        self.assertTrue(registrar_nonce("def", procesados))
        self.assertEqual(procesados, ["abc", "def"])

    def test_procesados_se_acota(self):
        procesados = []
        for i in range(250):
            registrar_nonce(f"n-{i}", procesados)
        self.assertEqual(len(procesados), 200)
        self.assertEqual(procesados[-1], "n-249")


if __name__ == "__main__":
    unittest.main()
