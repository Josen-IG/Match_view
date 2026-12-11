"""Marcadores manuales de Match_view (versión manual, sin YOLO).

SEPARACIÓN DE PROYECTOS (decisión de Josenrique, 2026-12-10): en
Match_view se quita TODO lo de modelos y análisis de vídeo con YOLO,
sin excepción. Eso queda exclusivo para Game-view, que queda en PAUSA
tal como está en el commit 800e138, sin tocarlo ni subir nada en este
trabajo. Match_view manual sí reproduce vídeo para marcar a mano sobre
su tiempo, pero sin ninguna detección automática, sin cargar pesos y sin
video_track.py.

Un marcador es un hecho que pone un usuario viendo el partido (en vivo o
en vídeo), nunca algo generado por un modelo. Este módulo es solo stdlib:
no importa streamlit, ni video_track, ni ultralytics, ni ningún peso.

Esquema de un marcador (dict, compatible con las columnas que ya usa
``match.py`` en su pantalla de partido, más los campos nuevos de vídeo):

    id               int, correlativo dentro del partido
    partido_id       str, p. ej. "2026-12-10_cirbonero-vs-milagres_j12"
    periodo          "1ª Parte" | "2ª Parte"
    minuto           "MM:SS" de partido (00:00 - 120:00)
    minuto_s         int, segundos de partido
    tiempo_video_s   int | None, segundo del archivo de vídeo (si se marca
                     sobre vídeo; None si se marca en vivo sin vídeo)
    equipo           nombre exacto del equipo local o visitante
    tipo             uno de TIPOS (ver abajo)
    detalle          sub-tipo, p. ej. "Gol" / "A puerta" / "Amarilla"
    jugador          "Nº dorsal Nombre" | None
    jugador_2        segundo jugador según el tipo (receptor en Pase,
                     jugador que entra en Sustitución) | None
    zona             "Z1 - Def. Izq" ... "Z9 - Ataque Der" | None
    nota             texto libre, máx. 280 caracteres
    origen           siempre "manual"

Tipos propuestos para Regional Preferente (Evento / Detalle):
    gol             Tiro / Gol
    tiro_puerta     Tiro / A puerta
    tiro_fuera      Tiro / Fuera
    corner          ABP / Córner
    falta           Falta / Cometida
    amarilla        Disciplina / Amarilla
    roja            Disciplina / Roja
    fuera_juego     Falta / Fuera de juego
    sustitucion     Sustitución / Cambio
    parada          Portero / Parada
    perdida         Posesión / Pérdida
    recuperacion    Defensa / Recuperación
    pase            Pase / Completado | Fallido  (opcional: solo para
                     mantener la red de pases del dashboard actual)
    centro          Ataque / Centro             (opcional)
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# Minuto de partido: 00:00 a 120:00 (90 min + prórroga). El descuento va
# dentro del minuto, no se valida por periodo: un gol en el 47' de la
# 1ª parte es válido y no se rechaza por "estar fuera de periodo".
MIN_SEGUNDOS = 0
MAX_SEGUNDOS = 120 * 60
NOTA_MAX = 280

TIPOS = {
    "gol": ("Tiro", "Gol"),
    "tiro_puerta": ("Tiro", "A puerta"),
    "tiro_fuera": ("Tiro", "Fuera"),
    "corner": ("ABP", "Córner"),
    "falta": ("Falta", "Cometida"),
    "amarilla": ("Disciplina", "Amarilla"),
    "roja": ("Disciplina", "Roja"),
    "fuera_juego": ("Falta", "Fuera de juego"),
    "sustitucion": ("Sustitución", "Cambio"),
    "parada": ("Portero", "Parada"),
    "perdida": ("Posesión", "Pérdida"),
    "recuperacion": ("Defensa", "Recuperación"),
    "pase": ("Pase", "Completado"),  # Detalle real: Completado | Fallido
    "centro": ("Ataque", "Centro"),
}

# Tipos que exigen un jugador concreto (no vale dejarlo en blanco).
REQUIERE_JUGADOR = {"gol", "tiro_puerta", "tiro_fuera", "amarilla", "roja",
                    "parada", "fuera_juego"}
# Tipos que exigen segundo jugador: sustitución (entra) y pase (receptor).
REQUIERE_JUGADOR_2 = {"sustitucion", "pase"}

ZONAS = {
    "Z1 - Def. Izq", "Z2 - Def. Centro", "Z3 - Def. Der",
    "Z4 - Medio Izq", "Z5 - Medio Centro", "Z6 - Medio Der",
    "Z7 - Ataque Izq", "Z8 - Ataque Centro", "Z9 - Ataque Der",
}

PERIODOS = {"1ª Parte", "2ª Parte"}

_MMSS = re.compile(r"^(\d{1,3}):([0-5]\d)$")


def mmss_a_segundos(minuto: str) -> int:
    """'47:30' -> 2850. Lanza ValueError si el formato o el rango no valen."""
    match = _MMSS.match((minuto or "").strip())
    if not match:
        raise ValueError(f"Minuto inválido: {minuto!r} (usa MM:SS, p. ej. 47:30)")
    total = int(match.group(1)) * 60 + int(match.group(2))
    if not MIN_SEGUNDOS <= total <= MAX_SEGUNDOS:
        raise ValueError(f"Minuto fuera de rango (00:00-120:00): {minuto!r}")
    return total


def segundos_a_mmss(segundos: int) -> str:
    return f"{int(segundos) // 60:02d}:{int(segundos) % 60:02d}"


@dataclass
class Marcador:
    tipo: str
    equipo: str
    minuto: str
    periodo: str = "1ª Parte"
    jugador: str | None = None
    jugador_2: str | None = None
    zona: str | None = None
    nota: str = ""
    tiempo_video_s: int | None = None
    detalle: str | None = None
    id: int = 0
    origen: str = "manual"
    minuto_s: int = field(init=False, default=0)

    def __post_init__(self):
        self.minuto_s = mmss_a_segundos(self.minuto)
        self.minuto = segundos_a_mmss(self.minuto_s)

    def a_dict(self) -> dict:
        evento, detalle_defecto = TIPOS[self.tipo]
        return {
            "ID": self.id,
            "Periodo": self.periodo,
            "Minuto": self.minuto,
            "Minuto_s": self.minuto_s,
            "Tiempo_video_s": self.tiempo_video_s,
            "Equipo": self.equipo,
            "Zona": self.zona,
            "Evento": evento,
            "Detalle": self.detalle or detalle_defecto,
            "Jugador": self.jugador,
            "Receptor": self.jugador_2,
            "Nota": self.nota,
            "Origen": self.origen,
        }


def validar_marcador(marcador: Marcador, equipos: list[str],
                     convocatoria: dict[str, list[str]] | None = None) -> list[str]:
    """Devuelve la lista de errores; vacía = marcador válido.

    ``equipos``: [local, visitante] exactos. ``convocatoria``: opcional,
    {equipo: ["#9 Nombre", ...]}; si se pasa, el jugador tiene que estar
    en la convocatoria de su equipo.
    """
    errores: list[str] = []
    if marcador.tipo not in TIPOS:
        errores.append(f"Tipo desconocido: {marcador.tipo!r}")
        return errores  # sin tipo válido no se puede validar nada más
    if marcador.equipo not in equipos:
        errores.append(f"Equipo no válido: {marcador.equipo!r} "
                       f"(tiene que ser {equipos[0]!r} o {equipos[1]!r})")
    if marcador.periodo not in PERIODOS:
        errores.append(f"Periodo no válido: {marcador.periodo!r}")
    if marcador.tipo in REQUIERE_JUGADOR and not marcador.jugador:
        errores.append(f"El tipo {marcador.tipo!r} exige un jugador")
    if marcador.tipo in REQUIERE_JUGADOR_2 and not marcador.jugador_2:
        errores.append(f"El tipo {marcador.tipo!r} exige un segundo jugador")
    if (marcador.jugador and marcador.jugador_2
            and marcador.jugador == marcador.jugador_2):
        errores.append("El jugador y el segundo jugador no pueden ser el mismo")
    if marcador.zona is not None and marcador.zona not in ZONAS:
        errores.append(f"Zona no válida: {marcador.zona!r}")
    if len(marcador.nota or "") > NOTA_MAX:
        errores.append(f"La nota supera los {NOTA_MAX} caracteres")
    if marcador.tiempo_video_s is not None and marcador.tiempo_video_s < 0:
        errores.append("El tiempo de vídeo no puede ser negativo")
    if marcador.detalle == "Fallido" and marcador.tipo != "pase":
        errores.append("El detalle 'Fallido' solo vale para el pase")
    if convocatoria and marcador.jugador:
        lista = convocatoria.get(marcador.equipo, [])
        if lista and marcador.jugador not in lista:
            errores.append(f"El jugador {marcador.jugador!r} no está en la "
                           f"convocatoria de {marcador.equipo!r}")
    return errores


def crear_marcador(tipo: str, equipo: str, minuto: str, equipos: list[str],
                   convocatoria: dict[str, list[str]] | None = None,
                   **kwargs) -> Marcador:
    """Crea un marcador o lanza ValueError con todos los errores juntos."""
    marcador = Marcador(tipo=tipo, equipo=equipo, minuto=minuto, **kwargs)
    errores = validar_marcador(marcador, equipos, convocatoria)
    if errores:
        raise ValueError("; ".join(errores))
    return marcador


def goles_por_equipo(marcadores: list[Marcador]) -> dict[str, int]:
    """Goles manuales por equipo, por nombre de equipo."""
    goles: dict[str, int] = {}
    for m in marcadores:
        if m.tipo == "gol":
            goles[m.equipo] = goles.get(m.equipo, 0) + 1
    return goles


def contar_por_tipo(marcadores: list[Marcador], equipo: str) -> dict[str, int]:
    """Conteo de marcadores por tipo para un equipo (0 si no hay ninguno)."""
    conteo = {tipo: 0 for tipo in TIPOS}
    for m in marcadores:
        if m.equipo == equipo:
            conteo[m.tipo] += 1
    return conteo


def resumen_partido(marcadores: list[Marcador], equipos: list[str]) -> dict:
    """Resumen postpartido SOLO con datos manuales.

    La posesión NO se calcula aquí: no se puede inventar desde marcadores
    sueltos (son hechos puntuales, no posesión continua). Si el usuario
    quiere una posesión estimada, la introduce él a mano y se guarda aparte
    con la etiqueta "estimada por el usuario". Ver PLAN_MANUAL.md.
    """
    local, visitante = equipos
    goles = goles_por_equipo(marcadores)
    return {
        "marcador": {local: goles.get(local, 0),
                     visitante: goles.get(visitante, 0)},
        "por_equipo": {eq: contar_por_tipo(marcadores, eq) for eq in equipos},
        "total_marcadores": len(marcadores),
        "posesion": None,  # a propósito: solo manual, nunca calculada aquí
        "timeline": sorted((m.a_dict() for m in marcadores),
                           key=lambda d: d["Minuto_s"]),
    }


# --- Eventos del componente HTML de la pantalla Partido -------------------
# El frontend (partido_html/index.html) manda dicts por
# Streamlit.setComponentValue. Aquí se normalizan y validan de forma pura
# (sin Streamlit) antes de que match.py los guarde con crear_marcador:
# nada que venga del JS se guarda sin pasar por esta validación y por la
# de crear_marcador. Cada evento lleva un nonce único para procesarlo una
# sola vez, porque el valor del componente persiste entre reruns.

ACCIONES_COMPONENTE = {"marcar", "borrar", "deshacer"}
FUENTES_MINUTO = {"video", "cronometro"}


def _entero_no_negativo(valor, campo):
    if isinstance(valor, bool) or not isinstance(valor, (int, float)):
        raise ValueError(f"{campo} no válido: {valor!r}")
    entero = int(round(valor))
    if entero < 0:
        raise ValueError(f"{campo} no puede ser negativo: {valor!r}")
    return entero


def _texto_opcional(valor, campo):
    if valor is None:
        return None
    if not isinstance(valor, str):
        raise ValueError(f"{campo} no válido: {valor!r}")
    texto = valor.strip()
    return texto or None


def normalizar_evento_componente(payload):
    """Normaliza un evento del componente HTML o lanza ValueError.

    Devuelve un dict con accion, nonce y, según la acción, los campos del
    marcador (marcar), el id a borrar (borrar) o nada más (deshacer).
    El minuto se valida como MM:SS 00:00-120:00 y tiempo_video_s/saque_s
    como enteros >= 0 (el JS manda currentTime en segundos, puede ser
    float). Equipo, periodo, jugador y convocatoria se validan después en
    crear_marcador, que conoce el partido.
    """
    if not isinstance(payload, dict):
        raise ValueError(f"Evento del componente no válido: {payload!r}")
    accion = payload.get("accion")
    if accion not in ACCIONES_COMPONENTE:
        raise ValueError(f"Acción del componente desconocida: {accion!r}")
    nonce = payload.get("nonce")
    if not isinstance(nonce, str) or not nonce.strip():
        raise ValueError("Evento del componente sin nonce")
    evento = {"accion": accion, "nonce": nonce.strip()}
    if accion == "deshacer":
        return evento
    if accion == "borrar":
        evento["id"] = _entero_no_negativo(payload.get("id"), "id")
        if evento["id"] == 0:
            raise ValueError("id a borrar no válido: 0")
        return evento
    tipo = payload.get("tipo")
    if tipo not in TIPOS:
        raise ValueError(f"Tipo desconocido: {tipo!r}")
    evento["tipo"] = tipo
    for campo in ("equipo", "periodo"):
        valor = payload.get(campo)
        if not isinstance(valor, str) or not valor.strip():
            raise ValueError(f"{campo} no válido: {valor!r}")
        evento[campo] = valor.strip()
    if evento["periodo"] not in PERIODOS:
        raise ValueError(f"Periodo no válido: {evento['periodo']!r}")
    minuto = payload.get("minuto")
    if not isinstance(minuto, str):
        raise ValueError(f"Minuto no válido: {minuto!r}")
    evento["minuto"] = segundos_a_mmss(mmss_a_segundos(minuto.strip()))
    tiempo_video = payload.get("tiempo_video_s")
    evento["tiempo_video_s"] = (
        None if tiempo_video is None
        else _entero_no_negativo(tiempo_video, "tiempo_video_s"))
    # Fuente del minuto: el selector vive en el HTML. Con "cronometro"
    # el minuto es el del cronómetro en vivo y nunca se guarda tiempo
    # de vídeo, aunque el frontend lo mandara. Sin fuente (payloads de
    # versiones anteriores) se asume "video".
    fuente = payload.get("fuente") or "video"
    if fuente not in FUENTES_MINUTO:
        raise ValueError(f"Fuente del minuto no válida: {fuente!r}")
    evento["fuente"] = fuente
    if fuente == "cronometro":
        evento["tiempo_video_s"] = None
    saque = payload.get("saque_s")
    evento["saque_s"] = (
        None if saque is None else _entero_no_negativo(saque, "saque_s"))
    zona = _texto_opcional(payload.get("zona"), "zona")
    if zona is not None and zona not in ZONAS:
        raise ValueError(f"Zona no válida: {zona!r}")
    evento["zona"] = zona
    evento["jugador"] = _texto_opcional(payload.get("jugador"), "jugador")
    evento["jugador_2"] = _texto_opcional(
        payload.get("jugador_2"), "jugador_2")
    detalle = _texto_opcional(payload.get("detalle"), "detalle")
    if detalle == "Fallido" and tipo != "pase":
        raise ValueError("El detalle 'Fallido' solo vale para el pase")
    evento["detalle"] = detalle
    nota = payload.get("nota") or ""
    if not isinstance(nota, str):
        raise ValueError(f"nota no válida: {nota!r}")
    if len(nota) > NOTA_MAX:
        raise ValueError(f"La nota supera los {NOTA_MAX} caracteres")
    evento["nota"] = nota
    reemplazar = payload.get("reemplazar_id")
    if reemplazar is not None:
        reemplazar = _entero_no_negativo(reemplazar, "reemplazar_id")
        if reemplazar == 0:
            reemplazar = None
    evento["reemplazar_id"] = reemplazar
    return evento


def registrar_nonce(nonce, procesados):
    """True si el nonce es nuevo (y queda registrado); False si ya se
    procesó. `procesados` es una colección mutable de nonces ya vistos;
    se acota a los últimos 200 para que no crezca sin fin en la sesión."""
    if nonce in procesados:
        return False
    procesados.append(nonce)
    del procesados[:-200]
    return True
