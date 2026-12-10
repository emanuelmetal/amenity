"""Declared income against the bank and what was billed. Invented data only."""

from alas3.ingresos import build, prorrateadas, report
from alas3.schemas import BankStatement, Fondo, Liquidacion, LiquidacionLine, Resumen, ResumenItem


def _items(*rows):
    return [ResumenItem(concepto=c, importe=v, tipo=t) for c, v, t in rows]


def _liq(period, ingresos, resumen, fondo=None):
    return Liquidacion(
        period=period,
        total=700.0,
        lines=[LiquidacionLine(rubro="R", concepto="GASTO", importe=700.0, page_no=1)],
        resumen=Resumen(items=resumen, ingresos=ingresos, saldo_inicial=0, saldo_final=300.0),
        fondo=fondo,
    )


def _stmt(period, creditos, propios=0.0):
    return BankStatement(
        banco="Banco Ejemplo", desde=f"{period}-01", hasta=f"{period}-28", saldo_inicial=0, saldo_final=250.0,
        creditos=creditos, creditos_propios=propios, debitos=650.0, page_nos=[1], movements=[],
    )  # fmt: skip


DEC = _liq(
    "2025-12",
    1100.0,
    _items(("EXPENSAS COMUNES", 1000.0, "ingreso"), ("recupero gastos de cobranza", 100.0, "ingreso"),
           ("Gastos Cobranza", 100.0, "egreso"), ("pasado a fondo de obra", 50.0, "egreso")),
    Fondo(saldo_inicial=0, saldo_final=40.0, items=_items(
        ("345 CTA INVERSION OBRA", 200.0, "ingreso"), ("ingreso de fondo corriente para obra", 50.0, "ingreso"),
        ("Intereses FCI", 30.0, "ingreso"), ("168 MANO DE OBRA", 240.0, "egreso"))),
)  # fmt: skip
JAN = _liq("2026-01", 900.0, _items(("EXPENSAS COMUNES", 900.0, "ingreso")))


def test_books_leave_out_recoveries_internal_transfers_and_interest():
    (r,) = build(["2025-12"], {"2025-12": DEC}, {"2025-12": _stmt("2025-12", 5900.0, 5000.0)}, {})
    assert (r.entra, r.sale, r.saldo, r.intereses) == (1200.0, 940.0, 340.0, 30.0)
    # The consorcio's own money (plazo fijo) is not income.
    assert (r.banco_entra, r.banco_propio) == (900.0, 5000.0)


def test_month_without_statement_is_not_a_gap():
    rows = build(["2025-12", "2026-01"], {"2025-12": DEC, "2026-01": JAN}, {"2025-12": _stmt("2025-12", 900.0)}, {})
    assert rows[1].banco_entra is None
    text = "\n".join(report(rows))
    assert "sin resumen" in text and "En los 1 meses" in text
    assert "25,0 % de lo que entra" in text  # (1200 - 900) / 1200: January is not in the total


def test_billed_is_compared_with_the_next_month_and_never_estimated():
    rows = build(["2025-12", "2026-01"], {"2025-12": DEC, "2026-01": JAN}, {}, {"2025-12": 950.0, "2026-01": 1.0})
    assert [r.emitido for r in rows] == [None, 950.0]
    text = "\n".join(report(rows))
    assert "no se sabe lo emitido para: 2025-12" in text


def test_prorrateadas():
    assert prorrateadas("x\nTOTAL EXPENSAS PRORRATEADAS:  $ 12.345.678,90\ny") == 12_345_678.90
    assert prorrateadas("nada") is None
