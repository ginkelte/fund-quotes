"""Adaptador StockAnalysis: serie del historial y respaldo con ``At close``."""

from __future__ import annotations

import pytest

from fund_quotes.sources import SourceError, stockanalysis


def _relleno(cuerpo: str) -> str:
    return "<html><body>" + cuerpo + " " * 60_000 + "</body></html>"


def _ficha_quote(p: str = "4851", td: str = "2026-12-24") -> str:
    cuerpo = (
        "<html><head><title>SNSE:CFMITNIPSA</title></head><body>"
        f'<div class="text-4xl font-bold">4,851.00</div>'
        '<div>At close: Dec 24, 2026</div>'
        f'<script>quote:{{e:false,p:{p},c:0,u:"At close: Dec 24, 2026",'
        f'td:"{td}",uid:"SNSE-CFMITNIPSA"}},archived:false</script>'
        "</body></html>"
    )
    return _relleno(cuerpo)


# ── Fixture verbatim ─────────────────────────────────────────────────────────


def test_parsea_la_serie_del_fixture(html_stockanalysis_cfmitnipsa):
    serie = stockanalysis.parse_series(html_stockanalysis_cfmitnipsa, "CFMITNIPSA")
    assert len(serie) == 50
    assert serie[0].date.isoformat() == "2026-10-15"
    assert serie[-1].date.isoformat() == "2026-12-24"
    assert serie[-1].close == 4851.0
    por_fecha = {punto.date.isoformat(): punto.close for punto in serie}
    assert por_fecha["2026-12-21"] == 4827.0
    assert por_fecha["2026-12-22"] == 4811.8
    assert por_fecha["2026-12-23"] == 4851.0
    assert serie == sorted(serie, key=lambda punto: punto.date)


def test_parsea_la_ficha_con_at_close(html_stockanalysis_cfmitnipsa):
    quote = stockanalysis.parse_quote(html_stockanalysis_cfmitnipsa, "CFMITNIPSA")
    assert quote.date.isoformat() == "2026-12-24"
    assert quote.close == 4851.0


# ── Fallos accionables ───────────────────────────────────────────────────────


def test_pagina_de_bloqueo_falla():
    html = _relleno("<html><title>Attention Required! | Cloudflare</title></html>")
    with pytest.raises(SourceError) as excinfo:
        stockanalysis.parse_series(html, "CFMITNIPSA")
    assert "bloqueo" in str(excinfo.value)


def test_pagina_pequena_falla():
    with pytest.raises(SourceError) as excinfo:
        stockanalysis.parse_series("<html>corto</html>", "CFMITNIPSA")
    assert "demasiado pequeña" in str(excinfo.value)


def test_sin_tabla_de_historial_falla():
    html = _relleno("<html><body>SNSE:CFMITNIPSA sin tabla</body></html>")
    with pytest.raises(SourceError) as excinfo:
        stockanalysis.parse_series(html, "CFMITNIPSA")
    assert "Date y Close" in str(excinfo.value)


def test_ficha_sin_simbolo_falla():
    html = _ficha_quote().replace("SNSE:CFMITNIPSA", "SNSE:OTROFONDO").replace(
        "SNSE-CFMITNIPSA", "SNSE-OTROFONDO"
    )
    with pytest.raises(SourceError) as excinfo:
        stockanalysis.parse_quote(html, "CFMITNIPSA")
    assert "no coincide" in str(excinfo.value)


def test_ficha_sin_precio_ni_at_close_falla():
    html = _relleno("<html><body>SNSE:CFMITNIPSA sin datos</body></html>")
    with pytest.raises(SourceError) as excinfo:
        stockanalysis.parse_quote(html, "CFMITNIPSA")
    assert "no se encontró el último cierre" in str(excinfo.value)


def test_respuesta_vacia_falla():
    with pytest.raises(SourceError):
        stockanalysis.parse_series("", "CFMITNIPSA")


@pytest.mark.parametrize("ticker", ["", "cfmitnipsa", "../CFMITNIPSA", "A" * 16])
def test_ticker_invalido_falla(ticker):
    with pytest.raises(SourceError) as excinfo:
        stockanalysis.url_de(ticker)
    assert "ticker inválido" in str(excinfo.value)


# ── Descarga y respaldo interno ──────────────────────────────────────────────


def test_cargar_usa_el_historial_con_user_agent_de_navegador(
    monkeypatch, html_stockanalysis_cfmitnipsa
):
    llamadas: list[tuple[str, dict, int]] = []

    def falso(url, *, headers, min_bytes, **kwargs):
        llamadas.append((url, headers, min_bytes))
        return html_stockanalysis_cfmitnipsa

    monkeypatch.setattr(stockanalysis, "fetch_text", falso)
    serie, indice = stockanalysis.cargar("CFMITNIPSA")

    assert len(serie) == 50
    assert serie[-1].date.isoformat() == "2026-12-24"
    assert serie[-1].close == 4851.0
    assert indice is None
    assert llamadas == [
        (
            "https://stockanalysis.com/quote/snse/CFMITNIPSA/history/",
            stockanalysis.CABECERAS,
            stockanalysis.MIN_BYTES,
        )
    ]
    assert "Mozilla/5.0" in stockanalysis.CABECERAS["User-Agent"]


def test_cargar_si_el_historial_no_es_parseable_usa_la_ficha(monkeypatch):
    respuestas = [
        _relleno("<html><body>sin tabla</body></html>"),
        _ficha_quote(),
    ]
    urls: list[str] = []

    def falso(url, *, headers, min_bytes, **kwargs):
        urls.append(url)
        return respuestas.pop(0)

    monkeypatch.setattr(stockanalysis, "fetch_text", falso)
    serie, indice = stockanalysis.cargar("CFMITNIPSA")

    assert len(serie) == 1
    assert serie[0].date.isoformat() == "2026-12-24"
    assert serie[0].close == 4851.0
    assert indice is None
    assert urls == [
        "https://stockanalysis.com/quote/snse/CFMITNIPSA/history/",
        "https://stockanalysis.com/quote/snse/CFMITNIPSA/",
    ]


def test_cargar_con_historial_y_ficha_caidos_falla_con_ambos_motivos(monkeypatch):
    from fund_quotes.fetch import FetchError

    def falso(url, **kwargs):
        raise FetchError("la fuente respondió HTTP 403")

    monkeypatch.setattr(stockanalysis, "fetch_text", falso)
    with pytest.raises(SourceError) as excinfo:
        stockanalysis.cargar("CFMITNIPSA")
    assert "historial: la fuente respondió HTTP 403" in str(excinfo.value)
    assert "ficha: la fuente respondió HTTP 403" in str(excinfo.value)
