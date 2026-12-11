import unittest

from acceso import llave_correcta, resolver_llave


class TestResolverLlave(unittest.TestCase):
    def test_secret_ausente_cae_a_reserva(self):
        # En Streamlit Cloud st.secrets existe pero sin access_password:
        # .get() devuelve None y debe caer a la reserva, no devolver None.
        self.assertEqual(resolver_llave(None, None), "1234")

    def test_secret_vacio_cae_a_entorno(self):
        self.assertEqual(resolver_llave("", "clave-entorno"), "clave-entorno")
        self.assertEqual(resolver_llave("   ", None), "1234")

    def test_secret_entero_sin_comillas(self):
        # access_password = 1234 en TOML llega como entero.
        self.assertEqual(resolver_llave(1234, None), "1234")

    def test_secret_con_espacios_se_recorta(self):
        self.assertEqual(resolver_llave("  mi-llave  ", None), "mi-llave")

    def test_secret_manda_sobre_entorno(self):
        self.assertEqual(resolver_llave("del-secret", "del-entorno"), "del-secret")

    def test_entorno_manda_sobre_reserva(self):
        self.assertEqual(resolver_llave(None, "del-entorno"), "del-entorno")


class TestLlaveCorrecta(unittest.TestCase):
    def test_correcta_e_incorrecta(self):
        self.assertTrue(llave_correcta("1234", "1234"))
        self.assertFalse(llave_correcta("9999", "1234"))

    def test_espacios_alrededor_no_importan(self):
        self.assertTrue(llave_correcta(" 1234 ", "1234"))

    def test_vacia_nunca_entra(self):
        self.assertFalse(llave_correcta("", "1234"))
        self.assertFalse(llave_correcta(None, "1234"))


if __name__ == "__main__":
    unittest.main()
