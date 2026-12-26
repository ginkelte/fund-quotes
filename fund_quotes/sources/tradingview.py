"""Fuente D — TradingView (primaria de CFMITNIPSA).

``https://www.tradingview.com/symbols/<EXCHANGE>-<TICKER>/`` responde HTTP 200
con la ficha del símbolo y embebe el cierre diario en bloques
``<script type="application/prs.init-data+json">`` con el objeto
``daily_bar``::

    "daily_bar": {"close": "4851", "open": "4862.6", "high": "4862.6",
                  "low": "4851", "volume": "2667", "time": "1798070400"}

Cada bloque se pasa por ``json.loads`` (nunca ``eval``/``exec``) y se recorre
recursivamente buscando ``daily_bar``. ``time`` es epoch en segundos UTC y se
convierte con ``datetime.fromtimestamp(..., tz=UTC)``: ``1798070400`` es
``2026-12-24`` (no se desplaza a hora de Chile, que daría el día anterior).

No se usa ``trade.price``, que es el precio intradía. El adaptador devuelve
todos los ``daily_bar`` distintos que encuentre, ascendentes por fecha y sin
duplicados (hoy la ficha trae solo el último cierre, repetido en dos bloques).
"""

from __future__ import annotations

import json
import re
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation

from ..fetch import fetch_text
from ..quote import Quote, QuoteFormatError, close_desde_decimal
from . import SourceError

URL_BASE = "https://www.tradingview.com/symbols/"
FUENTE = "tradingview"

# La ficha real pesa ~300-340 KB; una página de bloqueo o de error queda muy
# por debajo de este piso.
MIN_BYTES = 50_000

# Firmas de página de bloqueo. No se busca la palabra aislada de reCAPTCHA
# porque la ficha legítima de TradingView incluye su configuración de
# reCAPTCHA en el HTML y daría un falso positivo.
_BLOQUEO_MARCAS = (
    "just a moment",
    "attention required",
    "verifying...",
    "verifying",
    "cf-chl",
)

_SIMBOLO_RE = re.compile(r"^[A-Z0-9]{1,10}-[A-Z0-9]{1,15}$")
_BLOQUES_RE = re.compile(
    r'<script[^>]*type=["\']application/prs\.init-data\+json["\'][^>]*>(.*?)</script>',
    re.DOTALL | re.IGNORECASE,
)


def url_de(simbolo: str) -> str:
    """URL de la ficha del símbolo; valida el formato antes de armar la ruta."""

    if not isinstance(simbolo, str) or not _SIMBOLO_RE.fullmatch(simbolo):
        raise SourceError(
            f"símbolo inválido para tradingview: {simbolo!r}; "
            "se exige el formato <BOLSA>-<TICKER> (por ejemplo BCS-CFMITNIPSA)"
        )
    return f"{URL_BASE}{simbolo}/"


def _simbolo_esperado(simbolo: str) -> str:
    """``BCS-CFMITNIPSA`` → ``BCS:CFMITNIPSA``, tal como lo publica la ficha."""

    bolsa, _, ticker = simbolo.partition("-")
    return f"{bolsa}:{ticker}"


def _marca_de_bloqueo(html: str) -> str | None:
    minusculas = html.lower()
    for marca in _BLOQUEO_MARCAS:
        if marca in minusculas:
            return marca
    return None


def _recorrer(objeto, daily_bars: list[dict], simbolos: list[str]) -> None:
    """Recorre el JSON buscando ``daily_bar`` y los ``pro_symbol`` declarados."""

    if isinstance(objeto, dict):
        for clave, valor in objeto.items():
            if clave == "daily_bar" and isinstance(valor, dict):
                daily_bars.append(valor)
            elif clave == "pro_symbol" and isinstance(valor, str):
                simbolos.append(valor)
            _recorrer(valor, daily_bars, simbolos)
    elif isinstance(objeto, list):
        for valor in objeto:
            _recorrer(valor, daily_bars, simbolos)


def _bloques_json(html: str) -> tuple[list, int]:
    """Parsea los bloques init-data; devuelve los JSON válidos y los ilegibles."""

    validos: list = []
    invalidos = 0
    for coincidencia in _BLOQUES_RE.finditer(html):
        cuerpo = coincidencia.group(1).strip()
        if not cuerpo:
            continue
        try:
            validos.append(json.loads(cuerpo))
        except ValueError:
            invalidos += 1
    return validos, invalidos


def _fecha_de_bar(bar: dict) -> date | None:
    bruto = bar.get("time")
    if isinstance(bruto, bool) or not isinstance(bruto, (int, float, str)):
        return None
    try:
        epoch = float(bruto)
    except ValueError:
        return None
    try:
        return datetime.fromtimestamp(epoch, tz=UTC).date()
    except (ValueError, OverflowError, OSError):
        return None


def _close_de_bar(bar: dict) -> Decimal | None:
    bruto = bar.get("close")
    if isinstance(bruto, bool) or bruto is None:
        return None
    try:
        valor = Decimal(str(bruto))
    except InvalidOperation:
        return None
    if not valor.is_finite() or valor <= 0:
        return None
    return valor


def parse_series(html: str, simbolo: str = "BCS-CFMITNIPSA") -> list[Quote]:
    """Serie ascendente de ``daily_bar`` de la ficha del símbolo."""

    if not isinstance(html, str) or not html:
        raise SourceError("la respuesta de tradingview está vacía")

    marca = _marca_de_bloqueo(html)
    if marca is not None:
        raise SourceError(
            f"la respuesta de tradingview para {simbolo} es una página de bloqueo "
            f"({marca}); no se intenta evadir el mecanismo del sitio"
        )

    tamano = len(html.encode("utf-8"))
    if tamano < MIN_BYTES:
        raise SourceError(
            f"la respuesta de tradingview para {simbolo} es demasiado pequeña "
            f"({tamano} bytes < {MIN_BYTES}); posible bloqueo o página de error"
        )

    bloques, invalidos = _bloques_json(html)
    if not bloques:
        raise SourceError(
            f"no se encontró daily_bar de {simbolo} en la ficha de tradingview: "
            "la página no trae bloques application/prs.init-data+json legibles "
            f"({invalidos} bloque(s) ilegibles; posible cambio de layout o bloqueo)"
        )

    daily_bars: list[dict] = []
    simbolos: list[str] = []
    for bloque in bloques:
        _recorrer(bloque, daily_bars, simbolos)

    esperado = _simbolo_esperado(simbolo)
    if esperado not in simbolos:
        disponibles = ", ".join(sorted(set(simbolos))) or "ninguno"
        raise SourceError(
            f"el símbolo de la ficha de tradingview no coincide: se pidió {esperado} "
            f"y la página declara {disponibles} (posible cambio de URL o de layout)"
        )

    if not daily_bars:
        raise SourceError(
            f"no se encontró daily_bar de {simbolo} en la ficha de tradingview "
            "(posible cambio de layout)"
        )

    por_fecha: dict[date, Decimal] = {}
    for bar in daily_bars:
        fecha = _fecha_de_bar(bar)
        valor = _close_de_bar(bar)
        if fecha is None or valor is None:
            continue
        por_fecha[fecha] = valor

    if not por_fecha:
        raise SourceError(
            f"tradingview no trae cierres utilizables para {simbolo} en daily_bar "
            "(time/close con formato inválido)"
        )

    serie: list[Quote] = []
    for fecha in sorted(por_fecha):
        try:
            cierre = close_desde_decimal(por_fecha[fecha])
        except QuoteFormatError as exc:
            raise SourceError(
                f"el cierre de tradingview para {simbolo} del {fecha.isoformat()} "
                f"no es válido: {exc}"
            ) from None
        serie.append(Quote(date=fecha, close=cierre))
    return serie


def parse_quote(html: str, simbolo: str = "BCS-CFMITNIPSA") -> Quote:
    """Cotización del ``daily_bar`` de fecha máxima."""

    return parse_series(html, simbolo)[-1]


def cargar(simbolo: str, con_indice: bool = False) -> tuple[list[Quote], None]:
    """Una petición a la ficha del símbolo; devuelve los ``daily_bar`` válidos."""

    serie = parse_series(fetch_text(url_de(simbolo), min_bytes=MIN_BYTES), simbolo)
    return serie, None
