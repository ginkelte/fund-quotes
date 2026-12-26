"""Cadena primaria/respaldo por fondo (§4): quién responde y qué se reporta.

Sin red: los tres adaptadores quedan reemplazados por fixtures vía ``fuentes``.
"""

from __future__ import annotations

from datetime import date

from conftest import correr, escribir_feed, feed_de, leer_json

from fund_quotes.fetch import FetchError


def _args(tmp_path, hoy: str, *extra, fondo=None):
    base = [
        "--out",
        str(tmp_path / "quotes"),
        "--status-page",
        str(tmp_path / "index.html"),
        "--today",
        hoy,
    ]
    if fondo is not None:
        base += ["--fondo", fondo]
    return base + list(extra)


# ── CFINRENTAS: dividendera primaria, aindependencia respaldo ────────────────


def test_cfinrentas_publica_con_dividendera_como_primaria(
    tmp_path, fuentes, capsys, html_dividendera_cfinrentas
):
    fuentes["error_d"] = None
    fuentes["d"] = html_dividendera_cfinrentas
    ruta = escribir_feed(
        tmp_path / "quotes" / "CFINRENTAS.json",
        feed_de("CFINRENTAS", [(date(2026, 10, 15), 2181.18), (date(2026, 10, 19), 2169.08)]),
    )

    codigo, out, err = correr(_args(tmp_path, "2026-10-22", fondo="CFINRENTAS"), capsys)

    datos = leer_json(ruta)
    assert codigo == 0
    assert err == ""
    # Catch-up: se rellena el hueco 16-10 → 19-10 con la serie de dividendera;
    # los puntos ya publicados conservan su valor exacto.
    assert datos["data"][0] == {"date": "2026-10-15", "close": 2181.18}
    assert [punto["date"] for punto in datos["data"]][-1] == "2026-10-22"
    assert {"date": "2026-10-19", "close": 2169.08} in datos["data"]
    fechas = [punto["date"] for punto in datos["data"]]
    assert fechas == sorted(fechas) and len(fechas) == len(set(fechas))
    assert datos["data"][-1] == {"date": "2026-10-22", "close": 2181.73}
    assert datos["updated"] == "2026-10-22"
    assert datos["source"] == "dividendera:CFINRENTAS"
    assert (
        "[OK] CFINRENTAS fecha=2026-10-22 close=2181.73 fuente=dividendera:CFINRENTAS" in out
    )
    assert "respaldo" not in out
    # No se consultó el respaldo: una sola petición, a la URL del nemo.
    assert fuentes["llamadas_b"] == 0
    assert fuentes["urls_d"] == ["https://www.dividendera.cl/CFINRENTAS"]


def test_cfinrentas_si_cae_dividendera_usa_independencia_y_avisa(
    tmp_path, fuentes, capsys
):
    fuentes["error_d"] = FetchError("la fuente respondió HTTP 503; se reintentará")
    ruta = escribir_feed(
        tmp_path / "quotes" / "CFINRENTAS.json",
        feed_de("CFINRENTAS", [(date(2026, 10, 14), 2175.45)]),
    )

    codigo, out, _ = correr(_args(tmp_path, "2026-10-19", fondo="CFINRENTAS"), capsys)

    datos = leer_json(ruta)
    assert codigo == 0
    assert datos["data"][-1] == {"date": "2026-10-15", "close": 2181.18}
    assert datos["source"] == "aindependencia:bolsa"
    assert (
        "[AVISO] CFINRENTAS se usó la fuente de respaldo aindependencia:bolsa: "
        "la primaria dividendera:CFINRENTAS falló (primaria dividendera:CFINRENTAS: "
        "la fuente respondió HTTP 503; se reintentará)" in out
    )
    assert "fuente=aindependencia:bolsa" in out
    assert out.index("[AVISO] CFINRENTAS") < out.index("[OK] CFINRENTAS")


def test_cfinrentas_con_ambas_fuentes_caidas_falla_con_los_dos_motivos(
    tmp_path, fuentes, capsys
):
    fuentes["error_d"] = FetchError("la fuente respondió HTTP 503; se reintentará")
    fuentes["error_b"] = FetchError("la fuente respondió HTTP 500; se reintentará")
    ruta = escribir_feed(
        tmp_path / "quotes" / "CFINRENTAS.json",
        feed_de("CFINRENTAS", [(date(2026, 10, 19), 2169.08)]),
    )
    antes = ruta.read_bytes()

    # CFMITNIPSA sigue sano por su primaria: el código de salida es "parcial".
    codigo, out, err = correr(_args(tmp_path, "2026-10-22"), capsys)

    assert codigo == 2
    assert ruta.read_bytes() == antes
    assert "[OK] CFMITNIPSA" in out and "fuente=ledgifi:9019" in out
    falla = next(linea for linea in out.splitlines() if linea.startswith("[FALLA] CFINRENTAS"))
    assert "fuente=dividendera:CFINRENTAS" in falla
    assert "primaria dividendera:CFINRENTAS: la fuente respondió HTTP 503" in falla
    assert "respaldo aindependencia:bolsa: la fuente respondió HTTP 500" in falla
    assert "[FALLA] CFINRENTAS" in err


def test_sin_cambios_reporta_la_fuente_usada(tmp_path, fuentes, capsys, html_dividendera_cfinrentas):
    fuentes["error_d"] = None
    fuentes["d"] = html_dividendera_cfinrentas
    escribir_feed(
        tmp_path / "quotes" / "CFINRENTAS.json",
        feed_de("CFINRENTAS", [(date(2026, 10, 22), 2181.73)]),
    )

    codigo, out, _ = correr(_args(tmp_path, "2026-10-22", fondo="CFINRENTAS"), capsys)

    assert codigo == 0
    assert (
        "[SIN CAMBIOS] CFINRENTAS fecha=2026-10-22 close=2181.73 "
        "fuente=dividendera:CFINRENTAS motivo=ya_publicado" in out
    )


# ── CFMITNIPSA: tradingview primaria (cierre BCS), stockanalysis respaldo ────


def test_cfmitnipsa_publica_con_tradingview_como_primaria(
    tmp_path, fuentes, capsys, html_tradingview_cfmitnipsa
):
    fuentes["error_tv"] = None
    fuentes["tv"] = html_tradingview_cfmitnipsa
    ruta = escribir_feed(
        tmp_path / "quotes" / "CFMITNIPSA.json",
        feed_de("CFMITNIPSA", [(date(2026, 12, 17), 4880.0), (date(2026, 12, 18), 4880.0)]),
    )

    codigo, out, err = correr(_args(tmp_path, "2026-12-26", fondo="CFMITNIPSA"), capsys)

    datos = leer_json(ruta)
    assert codigo == 0
    assert err == ""
    # TradingView publica el último daily_bar: 2026-12-24 con cierre 4851.
    assert datos["data"][-1] == {"date": "2026-12-24", "close": 4851.0}
    assert datos["updated"] == "2026-12-24"
    assert datos["source"] == "tradingview:BCS-CFMITNIPSA"
    assert (
        "[OK] CFMITNIPSA fecha=2026-12-24 close=4851 "
        "fuente=tradingview:BCS-CFMITNIPSA nuevos=1" in out
    )
    assert "respaldo" not in out
    # No se consultó ningún respaldo: una sola petición a la ficha del símbolo.
    assert fuentes["llamadas_sa"] == 0 and fuentes["llamadas_d"] == 0
    assert fuentes["llamadas_a"] == 0
    assert fuentes["urls_tv"] == ["https://www.tradingview.com/symbols/BCS-CFMITNIPSA/"]


def test_cfmitnipsa_si_cae_tradingview_usa_stockanalysis_y_avisa(
    tmp_path, fuentes, capsys, html_stockanalysis_cfmitnipsa
):
    fuentes["error_tv"] = FetchError(
        "la fuente respondió HTTP 403; se reintentará", retryable=True
    )
    fuentes["error_sa"] = None
    fuentes["sa"] = html_stockanalysis_cfmitnipsa
    ruta = escribir_feed(
        tmp_path / "quotes" / "CFMITNIPSA.json",
        feed_de("CFMITNIPSA", [(date(2026, 12, 18), 4880.0)]),
    )

    codigo, out, _ = correr(_args(tmp_path, "2026-12-26", fondo="CFMITNIPSA"), capsys)

    datos = leer_json(ruta)
    fechas = [punto["date"] for punto in datos["data"]]
    assert codigo == 0
    # El historial de StockAnalysis rellena 21, 22, 23 y 24 de diciembre.
    assert fechas[-4:] == ["2026-12-21", "2026-12-22", "2026-12-23", "2026-12-24"]
    assert datos["data"][-1] == {"date": "2026-12-24", "close": 4851.0}
    assert datos["source"] == "stockanalysis:CFMITNIPSA"
    assert (
        "[AVISO] CFMITNIPSA se usó la fuente de respaldo stockanalysis:CFMITNIPSA: "
        "la primaria tradingview:BCS-CFMITNIPSA falló (primaria "
        "tradingview:BCS-CFMITNIPSA: la fuente respondió HTTP 403" in out
    )
    assert "fuente=stockanalysis:CFMITNIPSA nuevos=4" in out
    assert out.index("[AVISO] CFMITNIPSA") < out.index("[OK] CFMITNIPSA")


def test_cfmitnipsa_si_cae_tradingview_y_stockanalysis_usa_dividendera(
    tmp_path, fuentes, capsys, html_dividendera_cfmitnipsa
):
    fuentes["error_tv"] = FetchError("la fuente respondió HTTP 403", retryable=True)
    fuentes["error_sa"] = FetchError("la fuente respondió HTTP 403", retryable=True)
    fuentes["error_d"] = None
    fuentes["d"] = html_dividendera_cfmitnipsa
    ruta = escribir_feed(
        tmp_path / "quotes" / "CFMITNIPSA.json",
        feed_de("CFMITNIPSA", [(date(2026, 10, 15), 5046.8), (date(2026, 10, 22), 4978.3)]),
    )

    codigo, out, _ = correr(_args(tmp_path, "2026-10-23", fondo="CFMITNIPSA"), capsys)

    datos = leer_json(ruta)
    fechas = [punto["date"] for punto in datos["data"]]
    assert codigo == 0
    assert fechas[0] == "2026-10-15"
    assert fechas[-1] == "2026-10-23"
    assert datos["data"][-1] == {"date": "2026-10-23", "close": 4937.2}
    assert datos["source"] == "dividendera:CFMITNIPSA"
    assert "[AVISO] CFMITNIPSA se usó la fuente de respaldo dividendera:CFMITNIPSA" in out
    assert "fuente=dividendera:CFMITNIPSA" in out
    assert fuentes["urls_d"] == ["https://www.dividendera.cl/CFMITNIPSA"]


def test_cfmitnipsa_si_cae_dividendera_usa_ledgifi_y_avisa(tmp_path, fuentes, capsys):
    fuentes["error_d"] = FetchError(
        "la fuente respondió HTTP 503; se reintentará", retryable=True
    )
    ruta = escribir_feed(
        tmp_path / "quotes" / "CFMITNIPSA.json",
        feed_de("CFMITNIPSA", [(date(2026, 10, 14), 5054.0853)]),
    )

    codigo, out, _ = correr(_args(tmp_path, "2026-10-19", fondo="CFMITNIPSA"), capsys)

    datos = leer_json(ruta)
    assert codigo == 0
    assert datos["data"][-1] == {"date": "2026-10-15", "close": 5054.2279}
    assert datos["source"] == "ledgifi:9019"
    assert (
        "[AVISO] CFMITNIPSA se usó la fuente de respaldo ledgifi:9019: "
        "la primaria tradingview:BCS-CFMITNIPSA falló (primaria "
        "tradingview:BCS-CFMITNIPSA: tradingview: fuente no habilitada en esta prueba" in out
    )
    assert "fuente=ledgifi:9019 nuevos=1" in out
    assert out.index("[AVISO] CFMITNIPSA") < out.index("[OK] CFMITNIPSA")


def test_cfmitnipsa_primaria_sin_indice_busca_el_indice_en_el_respaldo(
    tmp_path, fuentes, capsys, html_tradingview_cfmitnipsa
):
    """El índice solo vive en LedgiFi: se busca en la cadena aunque la cuota venga de TradingView."""

    fuentes["error_tv"] = None
    fuentes["tv"] = html_tradingview_cfmitnipsa
    escribir_feed(
        tmp_path / "quotes" / "CFMITNIPSA.json",
        feed_de("CFMITNIPSA", [(date(2026, 12, 18), 4880.0)]),
    )

    codigo, out, err = correr(
        _args(tmp_path, "2026-12-26", "--backfill", "10", fondo="CFMITNIPSA"), capsys
    )

    # La cuota se pidió a TradingView y el índice se fue a buscar a LedgiFi; como
    # el índice de LedgiFi no cubre el 24-12, el backfill se degrada a aviso y no
    # bloquea el feed (§5.2).
    assert codigo == 0
    assert err == ""
    assert "fuente=tradingview:BCS-CFMITNIPSA" in out
    assert "[AVISO] CFMITNIPSA backfill:" in out
    assert "2026-12-24" in out
    assert fuentes["llamadas_tv"] == 1
    # LedgiFi se lee dos veces cuando se pide el índice: markdown y HTML.
    assert fuentes["llamadas_a"] == 2
    assert not (tmp_path / "quotes" / "CFMITNIPSA.backfill.json").exists()


def test_cfmitnipsa_con_ambas_caidas_no_publica(tmp_path, fuentes, capsys):
    fuentes["error_tv"] = FetchError("la fuente respondió HTTP 403", retryable=True)
    fuentes["error_sa"] = FetchError("la fuente respondió HTTP 403", retryable=True)
    fuentes["error_d"] = FetchError("la fuente respondió HTTP 503", retryable=True)
    fuentes["error_a"] = FetchError("la fuente respondió HTTP 429", retryable=True)
    ruta = escribir_feed(
        tmp_path / "quotes" / "CFMITNIPSA.json",
        feed_de("CFMITNIPSA", [(date(2026, 10, 22), 4978.3)]),
    )
    antes = ruta.read_bytes()

    codigo, out, err = correr(_args(tmp_path, "2026-10-23", fondo="CFMITNIPSA"), capsys)

    assert codigo == 1
    assert ruta.read_bytes() == antes
    falla = next(linea for linea in out.splitlines() if linea.startswith("[FALLA] CFMITNIPSA"))
    assert "fuente=tradingview:BCS-CFMITNIPSA" in falla
    assert "primaria tradingview:BCS-CFMITNIPSA: la fuente respondió HTTP 403" in falla
    assert "respaldo stockanalysis:CFMITNIPSA: no se pudo obtener la cuota de CFMITNIPSA" in falla
    assert "respaldo dividendera:CFMITNIPSA: la fuente respondió HTTP 503" in falla
    assert "respaldo ledgifi:9019: no se pudo obtener la cuota de CFMITNIPSA" in falla
    assert "HTTP 429" in falla
    assert "[FALLA] CFMITNIPSA" in err


def test_la_pagina_de_estado_muestra_la_cadena(
    tmp_path, fuentes, capsys, html_dividendera_cfinrentas, html_tradingview_cfmitnipsa
):
    fuentes["error_d"] = None
    fuentes["d"] = html_dividendera_cfinrentas
    fuentes["error_tv"] = None
    fuentes["tv"] = html_tradingview_cfmitnipsa
    escribir_feed(
        tmp_path / "quotes" / "CFMITNIPSA.json",
        feed_de("CFMITNIPSA", [(date(2026, 12, 18), 4880.0)]),
    )
    escribir_feed(
        tmp_path / "quotes" / "CFINRENTAS.json",
        feed_de("CFINRENTAS", [(date(2026, 12, 24), 2181.73)]),
    )

    codigo, _, _ = correr(_args(tmp_path, "2026-12-26"), capsys)

    html = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert codigo == 0
    assert (
        "dividendera:CFINRENTAS (respaldo: aindependencia:bolsa, "
        "tradingview:BCS-CFINRENTAS)" in html
    )
    assert (
        "tradingview:BCS-CFMITNIPSA (respaldo: stockanalysis:CFMITNIPSA, "
        "dividendera:CFMITNIPSA, ledgifi:9019)" in html
    )
    assert 'class="alerta"' not in html
