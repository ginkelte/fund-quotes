"""Adaptador TradingView: parseo de ``daily_bar`` y fallos accionables."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from fund_quotes.sources import SourceError, tradingview


def _pagina(init_data, relleno: int = 60_000) -> str:
    bloque = json.dumps(init_data, separators=(",", ":"), ensure_ascii=False)
    return (
        '<html><body><script type="application/prs.init-data+json">'
        + bloque
        + "</script>"
        + " " * relleno
        + "</body></html>"
    )


def _simbolo(daily_bar: list[dict], pro_symbol: str | None = "BCS:CFMITNIPSA") -> dict:
    simbolo: dict = {"short_name": "CFMITNIPSA"}
    if pro_symbol is not None:
        simbolo["pro_symbol"] = pro_symbol
    simbolo["daily_bar"] = daily_bar[0]
    return {"data": {"symbol": simbolo}}


def _bar(fecha: str, close: str) -> dict:
    epoch = int(datetime.fromisoformat(fecha).replace(tzinfo=UTC).timestamp())
    return {"close": close, "open": close, "high": close, "low": close, "time": str(epoch)}


# ── Fixture verbatim ─────────────────────────────────────────────────────────


def test_parsea_el_fixture_de_cfmitnipsa(html_tradingview_cfmitnipsa):
    serie = tradingview.parse_series(html_tradingview_cfmitnipsa, "BCS-CFMITNIPSA")
    assert len(serie) == 1
    assert serie[0].date.isoformat() == "2026-12-24"
    assert serie[0].close == 4851.0


def test_la_fecha_es_utf_del_epoch_y_no_se_desplaza_a_santiago():
    """``1798070400`` es 2026-12-24 en UTC; en America/Santiago sería el 23."""

    html = _pagina(_simbolo([_bar("2026-12-24", "4851")]))
    quote = tradingview.parse_quote(html, "BCS-CFMITNIPSA")
    assert quote.date.isoformat() == "2026-12-24"
    assert datetime.fromtimestamp(1798070400, tz=UTC).date().isoformat() == "2026-12-24"


def test_varios_daily_bar_se_devuelven_ascendentes_y_sin_duplicados():
    html = _pagina(
        {
            "data": {
                "symbol": {"short_name": "CFMITNIPSA", "pro_symbol": "BCS:CFMITNIPSA"},
                "barras": [
                    {"daily_bar": _bar("2026-12-24", "4851")},
                    {"daily_bar": _bar("2026-12-22", "4811.8")},
                    {"daily_bar": _bar("2026-12-24", "4851")},
                    {"daily_bar": _bar("2026-12-23", "4851")},
                ],
            }
        }
    )
    serie = tradingview.parse_series(html, "BCS-CFMITNIPSA")
    assert [punto.date.isoformat() for punto in serie] == [
        "2026-12-22",
        "2026-12-23",
        "2026-12-24",
    ]
    assert [punto.close for punto in serie] == [4811.8, 4851.0, 4851.0]


def test_close_como_string_se_normaliza(html_tradingview_cfmitnipsa):
    assert tradingview.parse_quote(html_tradingview_cfmitnipsa).close == 4851.0


# ── Fallos accionables ───────────────────────────────────────────────────────


@pytest.mark.parametrize("marca", ["Just a moment...", "Attention Required!", "Verifying..."])
def test_pagina_de_bloqueo_falla(marca):
    html = f"<html><title>{marca}</title><body>{' ' * 60_000}</body></html>"
    with pytest.raises(SourceError) as excinfo:
        tradingview.parse_series(html, "BCS-CFMITNIPSA")
    assert "bloqueo" in str(excinfo.value)


def test_pagina_demasiado_pequena_falla():
    html = _pagina(_simbolo([_bar("2026-12-24", "4851")]), relleno=0)
    with pytest.raises(SourceError) as excinfo:
        tradingview.parse_series(html, "BCS-CFMITNIPSA")
    assert "demasiado pequeña" in str(excinfo.value)
    assert str(tradingview.MIN_BYTES) in str(excinfo.value)


def test_simbolo_ausente_falla():
    html = _pagina(_simbolo([_bar("2026-12-24", "4851")], pro_symbol=None))
    with pytest.raises(SourceError) as excinfo:
        tradingview.parse_series(html, "BCS-CFMITNIPSA")
    assert "no coincide" in str(excinfo.value)
    assert "BCS:CFMITNIPSA" in str(excinfo.value)


def test_simbolo_distinto_falla():
    html = _pagina(_simbolo([_bar("2026-12-24", "4851")], pro_symbol="BCS:CFINRENTAS"))
    with pytest.raises(SourceError) as excinfo:
        tradingview.parse_series(html, "BCS-CFMITNIPSA")
    assert "no coincide" in str(excinfo.value)
    assert "BCS:CFINRENTAS" in str(excinfo.value)


def test_sin_daily_bar_falla():
    html = _pagina({"data": {"symbol": {"pro_symbol": "BCS:CFMITNIPSA"}}})
    with pytest.raises(SourceError) as excinfo:
        tradingview.parse_series(html, "BCS-CFMITNIPSA")
    assert "daily_bar" in str(excinfo.value)


def test_sin_bloques_init_data_falla():
    html = "<html><body>" + " " * 60_000 + "</body></html>"
    with pytest.raises(SourceError) as excinfo:
        tradingview.parse_series(html, "BCS-CFMITNIPSA")
    assert "daily_bar" in str(excinfo.value)


def test_respuesta_vacia_falla():
    with pytest.raises(SourceError):
        tradingview.parse_series("", "BCS-CFMITNIPSA")


@pytest.mark.parametrize(
    "simbolo", ["", "CFMITNIPSA", "bcs-CFMITNIPSA", "BCS-../CFMITNIPSA", "BCS-" + "A" * 16]
)
def test_simbolo_invalido_falla_antes_de_armar_la_url(simbolo):
    with pytest.raises(SourceError) as excinfo:
        tradingview.url_de(simbolo)
    assert "símbolo inválido" in str(excinfo.value)


# ── Descarga ─────────────────────────────────────────────────────────────────


def test_cargar_pide_la_ficha_del_simbolo_con_piso_de_tamano(
    monkeypatch, html_tradingview_cfmitnipsa
):
    llamadas: list[tuple[str, int]] = []

    def falso(url, *, min_bytes, **kwargs):
        llamadas.append((url, min_bytes))
        return html_tradingview_cfmitnipsa

    monkeypatch.setattr(tradingview, "fetch_text", falso)
    serie, indice = tradingview.cargar("BCS-CFMITNIPSA")

    assert serie[0].date.isoformat() == "2026-12-24"
    assert serie[0].close == 4851.0
    assert indice is None
    assert llamadas == [
        ("https://www.tradingview.com/symbols/BCS-CFMITNIPSA/", tradingview.MIN_BYTES)
    ]
