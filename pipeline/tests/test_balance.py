"""The administrator's yearly balance and the ejercicio. Invented data only."""

from types import SimpleNamespace

import pymupdf

from alas3.balance import (
    Balance,
    Fund,
    Rubro,
    arithmetic,
    changes,
    continuity,
    parse_balance,
    reconcile,
    regroupings,
)
from alas3.config import ejercicio
from alas3.match import LineRef, TicketRef, match


def _pdf(path, rows):
    """rows: (y, text, x_left) or (y, amount, x_right): amounts right-aligned like the real one."""
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    for y, s, x in rows:
        if isinstance(s, str):
            page.insert_text((x, y), s, fontsize=7)
        else:
            text = f"{s:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
            page.insert_text((x - pymupdf.get_text_length(text, fontsize=7), y), text, fontsize=7)
    doc.save(path)
    return path


def test_parses_sections_columns_and_continuation_lines(tmp_path):
    p = _pdf(tmp_path / "b.pdf", [
        (40, "RESUMEN DE CUENTA ENTRE LOS PERÍODOS 09/2025 Y EL 08/2026", 140),
        (52, "Concepto Ingreso / Egreso", 120), (52, "Ingreso", 440), (52, "Egreso", 540),
        (64, "Saldo Inicial al Período 09/2025", 21), (64, 100.0, 470),
        (76, "EXPENSAS COMUNES", 21), (76, 1000.0, 470),
        (88, "pasado a fondo de obra", 21), (88, 50.0, 580),
        (100, "Total de Gastos", 21), (100, 900.0, 580),
        (112, "Saldo Final al Período 08/2026", 21), (112, 150.0, 580),
        (124, "DETALLE DE LOS GASTOS ENTRE LOS PERÍODOS 09/2025 Y EL 08/2026", 135),
        (136, "Concepto Gastos Detalle Gastos Gtos.A Gtos.B Gtos.C Tot.Rubro % Inc.", 52),
        (148, "SERVICIOS", 22), (148, 900.0, 540), (148, 100.0, 585),
        (160, "INTERVENCION GASISTA", 27), (160, 400.0, 360),
        (172, "MATRICULADO", 20),
        (178, "Dámaso Larrañaga 212, Nva. Cba.", 82), (178, "Dirección: Deán Funes", 450),  # letterhead of page 2
        (184, "E.P.E.C.", 27), (184, "Luz del edificio", 150), (184, 500.0, 360),
        (196, "Total de Gastos del Período: 09/2025", 20), (196, 900.0, 340), (196, 900.0, 540),
        (220, "FONDO DE RESERVA INGRESOS EGRESOS", 175),
        (232, "SALDO INICIAL 'FONDO DE RESERVA' AL 09/2025", 20), (232, 10.0, 495),
        (244, "Intereses", 20), (244, 5.0, 495),
        (256, "168 MANO DE OBRA", 20), (256, 12.0, 585),
        (268, "SALDO FINAL 'FONDO DE RESERVA' AL 08/2026", 15), (268, 3.0, 585),
        (290, "Saldo Disponible del consorcio $", 21), (290, 153.0, 330),
    ])  # fmt: skip
    b = parse_balance(p)
    assert (b.desde, b.hasta, b.saldo_inicial, b.total_gastos, b.saldo_final) == ("2025-09", "2026-08", 100, 900, 150)
    assert b.ingresos == [("EXPENSAS COMUNES", 1000.0)] and b.egresos == [("pasado a fondo de obra", 50.0)]
    assert [(r.nombre, r.total) for r in b.rubros] == [("SERVICIOS", 900.0)]
    assert b.rubros[0].items == [("INTERVENCION GASISTA MATRICULADO", 400.0), ("E.P.E.C.", 500.0)]
    assert b.rubros[0].detalles == {"E.P.E.C.": "Luz del edificio"}
    assert (b.fondo.nombre, b.fondo.saldo_inicial, b.fondo.saldo_final) == ("FONDO DE RESERVA", 10, 3)
    assert b.fondo.ingresos == [("Intereses", 5.0)] and b.fondo.egresos == [("168 MANO DE OBRA", 12.0)]
    assert b.cierre == {"Saldo Disponible del consorcio": 153.0}
    assert arithmetic(b) == []


def _bal(**kw):
    b = Balance(source="x", desde="2025-09", hasta="2026-08", saldo_inicial=100, ingresos=[("EXP", 1000)],
                total_gastos=900, saldo_final=200, rubros=[Rubro("R", 900, [("E.P.E.C.", 900)])],
                fondo=Fund("FONDO", 10, [], [("168 MANO DE OBRA", 4)], 6))  # fmt: skip
    for k, v in kw.items():
        setattr(b, k, v)
    return b


def test_arithmetic_flags_what_does_not_add_up():
    assert arithmetic(_bal()) == []
    problems = arithmetic(_bal(saldo_final=250, rubros=[Rubro("R", 900, [("E.P.E.C.", 800)])]))
    assert any("saldo final" in p for p in problems) and any("rubro R" in p for p in problems)
    assert any("13 meses" in p for p in arithmetic(_bal(desde="2025-08")))


def test_continuity_between_ejercicios():
    prev = _bal(desde="2024-09", hasta="2025-08", saldo_final=100, fondo=Fund("FONDO", 0, [], [], 10))
    assert continuity(prev, _bal()) == []
    out = continuity(prev, _bal(saldo_inicial=90, fondo=Fund("FONDO", 12, [], [], 6)))
    assert len(out) == 2 and "-10,00" in out[0] and "2,00" in out[1]


def test_reconcile_with_liquidaciones_by_concepto_and_fund():
    def liq(*lines):
        return SimpleNamespace(lines=[SimpleNamespace(concepto=c, importe=v, fondo=f) for c, v, f in lines])

    months = _bal().months()
    liqs = {p: liq() for p in months}
    liqs["2025-09"] = liq(("E.P.E.C.", 900, False), ("MANO DE OBRA", 4, True))
    assert reconcile(_bal(), liqs) == ([], [])
    liqs["2025-10"] = liq(("E.P.E.C.", 1, False))
    problems, _ = reconcile(_bal(), liqs)
    assert any(p.startswith("E.P.E.C.") for p in problems)
    del liqs["2026-08"]
    assert reconcile(_bal(), liqs)[1] == ["2026-08"]


def test_renamed_and_merged_conceptos_are_regroupings_not_problems():
    def liq(*lines):
        return SimpleNamespace(lines=[SimpleNamespace(concepto=c, importe=v, fondo=False) for c, v in lines])

    b = _bal(total_gastos=900, rubros=[Rubro("R", 900, [("SAC", 100), ("Impermeabilización terraza", 800)])], fondo=Fund())
    liqs = {p: liq() for p in b.months()}
    liqs["2025-09"] = liq(("2° SAC", 100), ("IMPERMEABILIZACION TERRAZA", 500), ("MANO DE OBRA TRABAJO DE", 300))
    assert reconcile(b, liqs) == ([], [])
    out = regroupings(b, liqs)
    assert any(x.startswith("SAC $ 100,00 = 2° SAC") for x in out)
    assert any("agrupa IMPERMEABILIZACION TERRAZA $ 500,00 + MANO DE OBRA TRABAJO DE" in x for x in out)
    liqs["2025-09"] = liq(("2° SAC", 100), ("IMPERMEABILIZACION TERRAZA", 500), ("MANO DE OBRA TRABAJO DE", 299))
    problems, _ = reconcile(b, liqs)
    assert any(p.startswith("IMPERMEABILIZACION") for p in problems) and any(p.startswith("MANO DE OBRA") for p in problems)


def test_a_reissued_balance_replaces_the_earlier_one(tmp_path, monkeypatch):
    import alas3.balance as balance

    for name in ("20261112-a.pdf", "20261126-b.pdf", "20251107-c.pdf"):
        (tmp_path / name).touch()
    olds = {"20251107-c.pdf": _bal(desde="2024-09", hasta="2025-08")}
    monkeypatch.setattr(balance, "parse_balance", lambda p: olds.get(p.name) or _bal(source=p.name, total_gastos=900 if "a" in p.name else 950))
    out = balance.load_balances(tmp_path)
    assert [b.desde for b in out] == ["2024-09", "2025-09"]
    assert out[1].source == "20261126-b.pdf" and [o.source for o in out[1].reemplaza] == ["20261112-a.pdf"]
    assert changes(out[1].reemplaza[0], out[1]) == ["total de gastos: $ 900,00 → $ 950,00"]


def test_ejercicio_runs_september_to_august():
    assert ejercicio("2025-09") == "2025-09" and ejercicio("2026-08") == "2025-09" and ejercicio("2026-09") == "2026-09"


def test_year_pass_proposes_a_late_receipt_of_the_same_ejercicio():
    line = LineRef(1, "2026-03", 5000.0, "SERVICIO TELEFONICO celular", None)
    # Dated before the line, handed in five months later: outside the usual window.
    late = TicketRef(10, "2026-02", 5000.0, "Telefonía celular recibo", None, bundle_period="2026-08")
    links = match([line], [late])
    assert [(x.ticket_id, x.status, x.reason) for x in links] == [(10, "pending", "mismo importe, otro mes del ejercicio")]
    # Never a receipt dated after the gasto, nor one of another ejercicio.
    after = TicketRef(11, "2026-05", 5000.0, "Telefonía celular recibo", None, bundle_period="2026-08")
    other = TicketRef(12, "2025-07", 5000.0, "Telefonía celular recibo", None, bundle_period="2026-08")
    assert match([line], [after, other]) == []
    # Two equally close candidates: left for a human.
    twin = TicketRef(13, "2026-02", 5000.0, "Telefonía celular recibo", None, bundle_period="2026-08")
    assert match([line], [late, twin]) == []


def _liq_full(lines=(), resumen=(), fondo=()):
    from alas3.schemas import Fondo, Liquidacion, LiquidacionLine, Resumen, ResumenItem

    return Liquidacion(
        period="2025-09",
        lines=[LiquidacionLine(rubro="R", concepto=c, importe=v, fondo=f, page_no=1) for c, v, f in lines],
        resumen=Resumen(items=[ResumenItem(concepto=c, importe=v, tipo=t) for c, v, t in resumen]),
        fondo=Fondo(items=[ResumenItem(concepto=c, importe=v, tipo=t) for c, v, t in fondo]),
    )


def test_rows_open_each_balance_line_into_the_liquidaciones():
    from alas3.balance import rows

    b = _bal(
        ingresos=[("EXPENSAS COMUNES", 1000), ("MULTA POR VIOLAC/REGL.", 35)], egresos=[("recupero gastos de cobranza", 5)],
        rubros=[Rubro("R", 900, [("SAC", 100), ("Impermeabilización terraza", 800)], {"Impermeabilización terraza": "D y B"})],
        fondo=Fund("FONDO DE OBRA", 10, [], [("168 MANO DE OBRA TRABAJO DE", 12)], 0),
    )  # fmt: skip
    liq = _liq_full(
        lines=[("2° SAC", 100, False), ("Impermeabilización terraza", 500, False), ("MANO DE OBRA TRABAJO DE", 300, False),
               ("MANO DE OBRA TRABAJO DE", 7, True), ("Mano de obra y Material", 5, True)],
        resumen=[("EXPENSAS COMUNES", 990, "ingreso"), ("MULTA POR VIOLAC/REGL. 6 D", 20, "ingreso"),
                 ("Multa por violación Reglam.", 15, "ingreso"), ("recupero gastos de cobranza", 5, "ingreso")],
        fondo=[("168 MANO DE OBRA TRABAJO DE (Obra X - Ing. Y)", 7, "egreso"), ("188 Mano de obra y Material (Ing. Y)", 5, "egreso")],
    )  # fmt: skip
    liqs = {p: liq if p == "2025-09" else SimpleNamespace(lines=[], resumen=None, fondo=None) for p in b.months()}
    out = {r.key: r for r in rows(b, liqs, {"2025-09": [1, 2, 3, 4, 5]})}
    exp = out["ingreso:EXPENSAS COMUNES"]
    assert (exp.importe, exp.liquidaciones) == (1000, 990)  # a difference stays visible
    multa = out["ingreso:MULTA POR VIOLAC/REGL."]
    assert multa.liquidaciones == 35 and len(multa.origen) == 2 and all("6 D" not in o["concepto"] for o in multa.origen)  # no unit next to a fine
    assert out["egreso:RECUPERO GASTOS DE COBRANZA"].origen[0]["tipo"] == "ingreso"  # moved across sides
    assert [o["concepto"] for o in out["gasto:SAC"].origen] == ["2° SAC"]
    imp = out["gasto:IMPERMEABILIZACION TERRAZA"]
    assert (imp.liquidaciones, sorted(imp.line_ids), imp.detalle, imp.rubro) == (800, [2, 3], "D y B", "R")
    fund = out["fondo_egreso:168"]
    assert (fund.liquidaciones, sorted(fund.line_ids)) == (12, [4, 5])  # 188 merged into 168
    assert all("Ing." not in o["concepto"] for o in fund.origen)  # who, never shown
    assert imp.meses == [{"period": "2025-09", "importe": 800}]


def test_publish_balance_sql_joins_notes_and_skips_balances_without_them():
    from alas3.publish import _balance_sql
    from alas3.schemas import BalanceNote, BalanceNotes, BalanceRowNote

    b = _bal()
    liqs = {p: SimpleNamespace(lines=[], resumen=None, fondo=None) for p in b.months()}
    liqs["2025-09"] = _liq_full(lines=[("E.P.E.C.", 900, False), ("MANO DE OBRA", 4, True)])
    notes = BalanceNotes(balances={"2025-09": BalanceNote(
        resumen="Cierra. CUIL 20-12345678-6", rows={"gasto:E.P.E.C.": BalanceRowNote(nota="Luz", observaciones=["2026-08-10", "x"])})})  # fmt: skip
    sql = "\n".join(_balance_sql([b], liqs, {"2025-09": [11, 12]}, notes, {"2026-08-10"}))
    assert "INSERT INTO balances" in sql and "20-12345678-6" not in sql  # redacted
    epec = next(s for s in sql.splitlines() if "'E.P.E.C.'" in s)
    assert "'Luz'" in epec and '["2026-08-10"]' in epec
    assert "INSERT INTO balance_row_lines" in sql and ", 11)" in sql
    assert "INSERT INTO balances" not in "\n".join(_balance_sql([b], liqs, {}, BalanceNotes(), set()))


def test_a_concepto_that_could_explain_two_lines_explains_neither():
    from alas3.balance import _regroup

    assert _regroup({"A": 90, "B": 90, "X": 10}, {"A": 100, "B": 100}) == []
    assert _regroup({"A": 90, "B": 80, "X": 10, "Y": 20}, {"A": 100, "B": 100}) == [("A", ["X"]), ("B", ["Y"])]


def test_the_forwardable_report_keeps_the_profession_and_drops_the_name():
    from alas3.balance_report import no_names

    assert no_names("«Honorarios profesionales – Arq. Allende» de septiembre") == "«Honorarios profesionales – arquitectura» de septiembre"
    assert no_names("mes 06/2026 Sr. Graneros") == "mes 06/2026 una persona"
    assert no_names("Colores Córdoba") == "Colores Córdoba"  # companies keep their names
