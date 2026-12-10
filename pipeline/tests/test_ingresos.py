"""Declared income against the bank and what was billed. Invented data only."""

from alas3.ingresos import build, mora_total, prorrateadas, report
from alas3.publish import build_sql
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
    assert "no se puede calcular: 2025-12, 2026-01" in text  # billed is known, the debt is not


def test_prorrateadas():
    assert prorrateadas("x\nTOTAL EXPENSAS PRORRATEADAS:  $ 12.345.678,90\ny") == 12_345_678.90
    assert prorrateadas("nada") is None


def test_only_the_change_in_debt_is_discounted():
    liqs = {"2025-12": DEC, "2026-01": JAN}
    rows = build(["2025-12", "2026-01"], liqs, {}, {"2025-12": 950.0}, {"2025-12": 300.0, "2026-01": 340.0})
    # 950 billed, 40 of new debt: 910 should have come in, 900 are declared.
    assert [(r.mora, r.mora_cambio, r.esperado) for r in rows] == [(300.0, None, None), (340.0, 40.0, 910.0)]
    assert build(["2026-01"], liqs, {}, {"2025-12": 950.0}, {"2026-01": 340.0})[0].esperado is None


DEBT = """Unidades con deudas al: 01/2026  Importe Mora Edificio: 1.234.000,00
Unidad  Importe  Unidad  Importe
 9/A 901  1.000.000,00  9/B 902  234.000,00"""


def test_of_the_debt_block_only_the_total_is_read():
    assert mora_total(DEBT) == 1_234_000.0
    assert mora_total("nada") is None
    assert mora_total(DEBT + "\nImporte Mora Edificio: 5,00") is None  # two totals: which one?


def test_published_months_carry_only_income_totals_never_the_debt():
    rows = build(["2026-01"], {"2026-01": JAN}, {}, {}, {"2026-01": mora_total(DEBT)})
    sql = [s for s in build_sql([], ingresos=rows).splitlines() if "ingresos_meses" in s]
    assert sql == [
        "DELETE FROM ingresos_meses;",
        "INSERT INTO ingresos_meses (period, declarado, banco) VALUES ('2026-01', 900.0, NULL);",
    ]
    assert "ingresos_meses" not in build_sql([])  # not given: published months untouched


def test_a_total_on_another_line_is_not_taken_from_a_unit():
    assert mora_total("Importe Mora Edificio:\n  1.000,00  9/A") is None


def test_a_liquidacion_that_does_not_close_keeps_its_month_without_figures():
    rows = build(["2025-12", "2026-01"], {"2025-12": DEC, "2026-01": JAN}, {"2026-01": _stmt("2026-01", 1.0)}, {},
                 {"2026-01": 5.0}, {"2026-01"})  # fmt: skip
    assert (rows[1].period, rows[1].entra, rows[1].expensas, rows[1].mora) == ("2026-01", None, None, 5.0)
    assert "no cierra" in "\n".join(report(rows))
    assert "('2026-01', NULL, NULL)" in build_sql([], ingresos=rows)
