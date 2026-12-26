"""Registro estático de los fondos soportados (allowlist de tickers).

Cada fondo declara su **cadena de fuentes** en orden de precedencia: la primera es
la primaria y las siguientes son respaldos que el CLI intenta si la anterior
lanza ``FetchError``/``SourceError`` (§4).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_TICKER_RE = re.compile(r"^[A-Z0-9]{1,15}$")


class CatalogError(ValueError):
    """Ticker desconocido o inválido."""


@dataclass(frozen=True)
class Fund:
    """Un fondo del catálogo, con su cadena de fuentes verificadas."""

    ticker: str
    name: str
    run: str
    sources: tuple[str, ...]
    url: str
    supports_backfill: bool = False

    @property
    def source(self) -> str:
        """Fuente primaria (la primera de la cadena)."""

        return self.sources[0]

    @property
    def adapter(self) -> str:
        """Nombre del adaptador de la fuente primaria."""

        return self.source.partition(":")[0]


FUNDS: tuple[Fund, ...] = (
    Fund(
        ticker="CFMITNIPSA",
        name="FM IT NOW S&P IPSA",
        run="9019-0",
        # TradingView publica el cierre bursátil (BCS) diario y responde 200 sin
        # captcha; StockAnalysis replica la misma serie y es el respaldo directo.
        # Dividendera queda como tercer eslabón (hoy bloqueada con 429 Vercel) y
        # LedgiFi al final: además de respaldo es la única fuente de la serie de
        # índice que alimenta --backfill.
        sources=(
            "tradingview:BCS-CFMITNIPSA",
            "stockanalysis:CFMITNIPSA",
            "dividendera:CFMITNIPSA",
            "ledgifi:9019",
        ),
        url="https://www.tradingview.com/symbols/BCS-CFMITNIPSA/",
        supports_backfill=True,
    ),
    Fund(
        ticker="CFINRENTAS",
        name="FI Independencia Rentas Inmobiliarias",
        run="7014-9",
        # Misma serie BCS que dividendera; la serie BOLSA de aindependencia está
        # congelada desde 2026-10-19 y se mantiene como respaldo. TradingView
        # (verificado con datos al 2026-12-24) queda como último respaldo.
        sources=(
            "dividendera:CFINRENTAS",
            "aindependencia:bolsa",
            "tradingview:BCS-CFINRENTAS",
        ),
        url="https://www.dividendera.cl/CFINRENTAS",
        supports_backfill=False,
    ),
)

_BY_TICKER = {fund.ticker: fund for fund in FUNDS}


def get_fund(ticker: str) -> Fund:
    """Devuelve el fondo del catálogo o lanza ``CatalogError``."""

    if not isinstance(ticker, str) or not _TICKER_RE.fullmatch(ticker):
        raise CatalogError(
            f"ticker inválido: {ticker!r}; se exige el formato ^[A-Z0-9]{{1,15}}$"
        )
    try:
        return _BY_TICKER[ticker]
    except KeyError:
        disponibles = ", ".join(fund.ticker for fund in FUNDS)
        raise CatalogError(
            f"ticker desconocido: {ticker}; disponibles: {disponibles}"
        ) from None


def tickers() -> tuple[str, ...]:
    return tuple(fund.ticker for fund in FUNDS)
