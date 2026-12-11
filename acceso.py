"""Llave de acceso de Match_view: lógica pura, sin Streamlit.

Orden de prioridad: secret de Streamlit (``access_password``), variable
de entorno ``MATCH_VIEW_PASSWORD`` y, si no hay ninguna, la llave de
reserva ``1234`` para no romper el acceso actual. Ojo: esa reserva está
en el código de un repo público, así que en Streamlit Cloud conviene
poner una llave propia en los secrets.
"""

LLAVE_RESERVA = "1234"


def _normalizar(valor):
    """Valor como texto sin espacios extremos; None si está vacío/ausente.

    En TOML, ``access_password = 1234`` sin comillas llega como entero:
    se convierte a texto para que también funcione.
    """
    if valor is None:
        return None
    texto = str(valor).strip()
    return texto or None


def resolver_llave(secret, entorno):
    """Llave esperada a partir del secret y de la variable de entorno."""
    return _normalizar(secret) or _normalizar(entorno) or LLAVE_RESERVA


def llave_correcta(introducida, esperada):
    """Compara ignorando espacios al principio y al final."""
    introducida = _normalizar(introducida)
    return introducida is not None and introducida == _normalizar(esperada)
