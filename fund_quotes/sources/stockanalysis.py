"""Fuente E — StockAnalysis (respaldo de CFMITNIPSA).

``https://stockanalysis.com/quote/snse/<TICKER>/history/`` publica la tabla
diaria de cierres del fondo en la Bolsa de Santiago (``SNSE``). El sitio exige
un User-Agent de navegador: con el UA por defecto de Python responde 403, así
que el adaptador envía uno completo.

La tabla de historial trae ``Date``, ``Open``, ``High``, ``Low``, ``Close``,
``Adj. Close``, ``Change`` y ``Volume``; se parsea con ``html.parser``
localizando las columnas por encabezado. Las fechas están en inglés
(``Dec 24, 2026``) y los precios con coma de miles (``4,851.00``).

Si la página de historial no entrega la tabla, se intenta la ficha principal
(``.../<TICKER>/``), que publica ``At close: Dec 24, 2026`` y el precio en su
objeto ``quote`` embebido. Si ambas fallan, se lanza ``SourceError`` nombrando
lo que devolvió cada una.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser

from ..fetch import FetchError, fetch_text
from ..quote import Quote, QuoteFormatError, close_desde_decimal
from . import SourceError

URL_BASE = "https://stockanalysis.com/quote/snse/"
FUENTE = "stockanalysis"

# La ficha principal pesa ~86 KB y el historial ~107 KB.
MIN_BYTES = 50_000

# User-Agent de navegador completo: con un UA de Python el sitio responde 403.
CABECERAS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

_BLOQUEO_MARCAS = (
    "just a moment",
    "attention required",
    "verifying...",
    "cf-chl",
)

_TICKER_RE = re.compile(r"^[A-Z0-9]{1,15}$")
_VACIOS = frozenset({"br", "img", "hr", "input", "meta", "link", "source", "wbr", "col"})


def url_de(ticker: str) -> str:
    """URL de la ficha principal del ticker, validando su formato."""

    if not isinstance(ticker, str) or not _TICKER_RE.fullmatch(ticker):
        raise SourceError(
            f"ticker inválido para stockanalysis: {ticker!r}; "
            "se exige el formato ^[A-Z0-9]{1,15}$"
        )
    return f"{URL_BASE}{ticker}/"


def url_historial(ticker: str) -> str:
    """URL de la tabla de cierres diarios del ticker."""

    return f"{url_de(ticker)}history/"


def _marca_de_bloqueo(html: str) -> str | None:
    minusculas = html.lower()
    for marca in _BLOQUEO_MARCAS:
        if marca in minusculas:
            return marca
    return None


def _verificar_cuerpo(html: str, ticker: str, contexto: str) -> None:
    if not isinstance(html, str) or not html:
        raise SourceError(f"la respuesta de stockanalysis ({contexto}) está vacía")
    marca = _marca_de_bloqueo(html)
    if marca is not None:
        raise SourceError(
            f"la respuesta de stockanalysis para {ticker} ({contexto}) es una página "
            f"de bloqueo ({marca}); no se intenta evadir el mecanismo del sitio"
        )
    tamano = len(html.encode("utf-8"))
    if tamano < MIN_BYTES:
        raise SourceError(
            f"la respuesta de stockanalysis para {ticker} ({contexto}) es demasiado "
            f"pequeña ({tamano} bytes < {MIN_BYTES}); posible bloqueo o página de error"
        )


class _Celda:
    __slots__ = ("profundidad", "tag", "texto")

    def __init__(self, tag: str) -> None:
        self.tag = tag
        self.texto = ""
        self.profundidad = 0


class _TablaParser(HTMLParser):
    """Colecta encabezados y filas de todas las tablas del documento."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tablas: list[dict] = []
        self._pila: list[dict] = []
        self._fila: list[_Celda] | None = None
        self._celda: _Celda | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self._pila.append({"header": [], "rows": []})
            return
        if not self._pila:
            return
        if tag == "tr":
            self._fila = []
        elif tag in ("td", "th"):
            celda = _Celda(tag)
            self._celda = celda
            if self._fila is not None:
                self._fila.append(celda)
        elif tag in _VACIOS:
            return
        elif self._celda is not None:
            self._celda.profundidad += 1

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag == "table":
            if self._pila:
                self.tablas.append(self._pila.pop())
            return
        if not self._pila:
            return
        if tag in ("td", "th"):
            self._celda = None
        elif tag == "tr":
            if self._fila is not None:
                tabla = self._pila[-1]
                if any(celda.tag == "th" for celda in self._fila):
                    tabla["header"] = [celda.texto.strip() for celda in self._fila]
                elif self._fila:
                    tabla["rows"].append(self._fila)
            self._fila = None
        elif tag in _VACIOS:
            return
        elif self._celda is not None:
            self._celda.profundidad = max(0, self._celda.profundidad - 1)

    def handle_data(self, data):
        if self._celda is not None:
            self._celda.texto += data


def _normalizar(texto: str) -> str:
    return re.sub(r"\s+", " ", texto).strip().lower()


def _tabla_de_historial(html: str) -> dict:
    parser = _TablaParser()
    parser.feed(html)
    parser.close()
    for tabla in parser.tablas:
        cabecera = [_normalizar(texto) for texto in tabla["header"]]
        if "date" in cabecera and "close" in cabecera:
            return tabla
    raise SourceError(
        "la página de historial de stockanalysis no trae la tabla con columnas "
        "Date y Close (posible cambio de layout)"
    )


def _fecha_en(texto: str) -> date | None:
    limpio = re.sub(r"\s+", " ", texto).strip()
    for formato in ("%b %d, %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(limpio, formato).date()
        except ValueError:
            continue
    return None


def _close_en(texto: str) -> Decimal | None:
    limpio = texto.replace(",", "").replace("$", "").strip()
    if not re.fullmatch(r"\d+(?:\.\d+)?", limpio):
        return None
    try:
        valor = Decimal(limpio)
    except InvalidOperation:
        return None
    if not valor.is_finite() or valor <= 0:
        return None
    return valor


def parse_series(html: str, ticker: str = "CFMITNIPSA") -> list[Quote]:
    """Serie ascendente de cierres diarios de la tabla de historial."""

    _verificar_cuerpo(html, ticker, "historial")

    tabla = _tabla_de_historial(html)
    cabecera = [_normalizar(texto) for texto in tabla["header"]]
    col_fecha = cabecera.index("date")
    col_close = cabecera.index("close")

    por_fecha: dict[date, Decimal] = {}
    for fila in tabla["rows"]:
        if len(fila) <= max(col_fecha, col_close):
            continue
        fecha = _fecha_en(fila[col_fecha].texto)
        valor = _close_en(fila[col_close].texto)
        if fecha is None or valor is None:
            continue
        por_fecha[fecha] = valor

    if not por_fecha:
        raise SourceError(
            f"la tabla de historial de stockanalysis no trae cierres válidos para {ticker}"
        )

    serie: list[Quote] = []
    for fecha in sorted(por_fecha):
        try:
            cierre = close_desde_decimal(por_fecha[fecha])
        except QuoteFormatError as exc:
            raise SourceError(
                f"el cierre de stockanalysis para {ticker} del {fecha.isoformat()} "
                f"no es válido: {exc}"
            ) from None
        serie.append(Quote(date=fecha, close=cierre))
    return serie


_QUOTE_OBJ = re.compile(r"quote:\{([^{}]*)\}")
_CAMPO_TD = re.compile(r'\bt[d]:\s*"(\d{4}-\d{2}-\d{2})"')
_CAMPO_P = re.compile(r"\bp:\s*(-?\d+(?:\.\d+)?)")
_AT_CLOSE = re.compile(r"At close:\s*([A-Z][a-z]{2} \d{1,2}, \d{4})")
_PRECIO_VISIBLE = re.compile(
    r'class="[^"]*text-4xl[^"]*"[^>]*>\s*([0-9][0-9,]*(?:\.[0-9]+)?)\s*<'
)


def parse_quote(html: str, ticker: str = "CFMITNIPSA") -> Quote:
    """Último cierre desde la ficha principal (objeto ``quote`` o texto visible)."""

    _verificar_cuerpo(html, ticker, "ficha")
    if f"SNSE:{ticker}" not in html and f"SNSE-{ticker}" not in html:
        raise SourceError(
            f"el símbolo de la ficha de stockanalysis no coincide con {ticker} "
            "(posible cambio de URL o de layout)"
        )

    coincidencia = _QUOTE_OBJ.search(html)
    if coincidencia is not None:
        bloque = coincidencia.group(1)
        td = _CAMPO_TD.search(bloque)
        precio = _CAMPO_P.search(bloque)
        if td is not None and precio is not None:
            try:
                fecha = date.fromisoformat(td.group(1))
                valor = Decimal(precio.group(1))
            except (ValueError, InvalidOperation):
                fecha, valor = None, None
            if fecha is not None and valor is not None and valor > 0:
                try:
                    return Quote(date=fecha, close=close_desde_decimal(valor))
                except QuoteFormatError as exc:
                    raise SourceError(
                        f"el cierre de stockanalysis para {ticker} no es válido: {exc}"
                    ) from None

    fecha_txt = _AT_CLOSE.search(html)
    precio_txt = _PRECIO_VISIBLE.search(html)
    if fecha_txt is not None and precio_txt is not None:
        fecha = _fecha_en(fecha_txt.group(1))
        valor = _close_en(precio_txt.group(1))
        if fecha is not None and valor is not None:
            try:
                return Quote(date=fecha, close=close_desde_decimal(valor))
            except QuoteFormatError as exc:
                raise SourceError(
                    f"el cierre de stockanalysis para {ticker} no es válido: {exc}"
                ) from None

    raise SourceError(
        f"no se encontró el último cierre de {ticker} en la ficha de stockanalysis "
        "(sin objeto quote con fecha/precio ni texto 'At close')"
    )


def cargar(ticker: str, con_indice: bool = False) -> tuple[list[Quote], None]:
    """Historial completo y, si no es parseable, la ficha con el último cierre."""

    motivos: list[str] = []

    try:
        html = fetch_text(url_historial(ticker), headers=CABECERAS, min_bytes=MIN_BYTES)
    except FetchError as exc:
        motivos.append(f"historial: {exc.motivo}")
    else:
        try:
            return parse_series(html, ticker), None
        except SourceError as exc:
            motivos.append(f"historial: {exc}")

    try:
        html = fetch_text(url_de(ticker), headers=CABECERAS, min_bytes=MIN_BYTES)
    except FetchError as exc:
        motivos.append(f"ficha: {exc.motivo}")
    else:
        try:
            return [parse_quote(html, ticker)], None
        except SourceError as exc:
            motivos.append(f"ficha: {exc}")

    raise SourceError(
        f"no se pudo obtener la cuota de {ticker} desde stockanalysis: "
        + "; ".join(motivos)
    )
