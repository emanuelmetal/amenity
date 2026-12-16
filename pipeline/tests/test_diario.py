"""The Libro diario: parsing, checks and the bank match. Invented data only."""

from datetime import date

import pymupdf
import pytest

from alas3.diario import (
    DiarioError,
    against_liquidacion,
    bank_match,
    check,
    load_diarios,
    match_lines,
    parse_diario,
    unpaid_report,
)
from alas3.match import LineRef
from alas3.publish import _diario_sql
from alas3.schemas import Diario, DiarioRow, Fondo, Liquidacion, LiquidacionLine, Resumen, ResumenItem

NAME = "INVENTADA de EJEMPLO, Ana María"
ROWS = [
    ("01/10/2025", "2/A", "402", "10/2025", ["001 EXPENSAS COMUNES"], "1000.00", "1100.00"),
    # Wrapped: one line above and one below the amounts. The balance goes negative.
    ("01/10/2025", "", "", "", ["503 APORTES ADMINISTRACION CENTRAL (obra", "explanada)"], "-1500.00", "-400.00"),
    ("02/10/2025", "", "", "", [f"Unidad: 403 2/B | {NAME}", "Luisa"], "500.50", "100.50"),
]


def _pdf(path, rows=ROWS, month="10/2025", opening="100.00", closing="100.50", issued="12/14/2026 8:26:19 PM"):
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=1008)

    def put(x, y, s, right=False):
        w = pymupdf.get_text_length(s, fontsize=8) if right else 0
        page.insert_text((x - w, y), s, fontsize=8)

    put(40, 80, f"Período: {month}")
    for x, s in ((47, "FECHA"), (93, "UNIDAD"), (141, "P.H."), (170, "PERÍODO"), (214, "CONCEPTO"), (462, "IMPORTE"), (545, "SALDO")):
        put(x, 110, s)
    put(214, 126, f"SALDO INICIAL AL PERÍODO {month}")
    put(573, 126, opening, True)
    y = 144
    for fecha, unidad, ph, per, concept, importe, saldo in rows:
        for x, s in ((41, fecha), (102, unidad), (144, ph), (174, per)):
            if s:
                put(x, y, s)
        for dy, s in zip((0,) if len(concept) == 1 else (-5, 4), concept, strict=True):
            put(214, y + dy, s)
        put(498, y, importe, True)
        put(573, y, saldo, True)
        y += 18
    put(214, y, f"SALDO AL FINAL DEL PERÍODO {month}")
    put(573, y, closing, True)
    put(40, 980, f"Emisión: {issued}")
    doc.save(path)
    return path


def test_parses_wrapped_rows_and_drops_the_owner_name(tmp_path):
    d = parse_diario(_pdf(tmp_path / "a.pdf"))
    assert check(d) == []
    assert (d.period, d.emitido, d.saldo_inicial, d.saldo_final) == ("2025-10", "2026-12-14 20:26:19", 100.0, 100.5)
    first, wrapped, owner = d.rows
    assert (first.fecha, first.unidad, first.ph, first.periodo, first.codigo) == ("2025-10-01", "2/A", 402, "2025-10", "001")
    assert (wrapped.concepto, wrapped.importe, wrapped.saldo) == ("APORTES ADMINISTRACION CENTRAL (obra explanada)", -1500.0, -400.0)
    assert (owner.unidad, owner.ph, owner.concepto) == ("2/B", 403, "Saldo a favor en cobranzas")
    sql = "\n".join(_diario_sql([d]))
    for text in (d.model_dump_json(), sql):
        assert not any(w in text for w in ("INVENTADA", "EJEMPLO", "Luisa", "Ana"))


def test_a_concept_that_may_name_an_owner_is_refused():
    for concepto in ("402 2/A | Fulana", "Unidad: 402 Fulana"):
        with pytest.raises(ValueError):
            DiarioRow(fecha="2025-10-01", concepto=concepto, importe=1, saldo=1, page=1)


def test_unreadable_row_stops_the_month_and_the_error_has_no_text(tmp_path):
    bad = [*ROWS[:2], ("02/10/2025", "", "", "", [f"Unidad 403 | {NAME}"], "500.50", "100.50")]
    with pytest.raises(DiarioError) as e:
        parse_diario(_pdf(tmp_path / "a.pdf", bad))
    assert "row 3" in str(e.value) and "INVENTADA" not in str(e.value)


@pytest.mark.parametrize("row", [
    ("01/10/2025", "", "", "", [f"Unidad 403 2/B {NAME}"], "1.00", "101.00"),
    ("01/10/2025", "", "", "", [f"403 2/B {NAME}"], "1.00", "101.00"),
    ("01/10/2025", "", "", "", [f"Saldo {NAME}"], "1.00", "101.00"),
    ("01/10/2025", "2/B", "403", "10/2025", ["001 EXPENSAS COMUNES INVENTADA"], "1.00", "101.00"),
])  # fmt: skip
def test_an_unknown_concept_holds_the_month_back(tmp_path, row):
    _pdf(tmp_path / "a.pdf", [row], closing="101.00")
    book = load_diarios(tmp_path)
    assert book.diarios == []
    assert "unknown concept" in " ".join(book.problems) and "INVENTADA" not in " ".join(book.problems)


def test_an_unreadable_reissue_holds_the_month_back(tmp_path):
    _pdf(tmp_path / "a.pdf")
    _pdf(tmp_path / "b.pdf", [("", "", "", "", ["001 EXPENSAS"], "1.00", "101.00")], closing="101.00", issued="12/15/2026 1:00:00 PM")
    book = load_diarios(tmp_path)
    assert book.diarios == [] and "2025-10" in book.problems[0]


def test_months_that_do_not_add_up_or_have_an_unknown_unit_are_left_out(tmp_path):
    _pdf(tmp_path / "a.pdf", closing="999.00")
    _pdf(tmp_path / "b.pdf", [("01/11/2025", "1/A", "9", "11/2025", ["001 EXPENSAS COMUNES"], "1.00", "101.00")], "11/2025", closing="101.00")
    _pdf(tmp_path / "c.pdf", month="12/2025")
    book = load_diarios(tmp_path)
    assert [d.period for d in book.diarios] == ["2025-12"]
    assert any("closing balance" in p for p in book.problems) and any("unknown unit" in p for p in book.problems)


def test_the_latest_issue_of_a_month_wins(tmp_path):
    _pdf(tmp_path / "z.pdf", ROWS[:1], closing="1100.00", issued="12/14/2026 9:00:00 AM")
    _pdf(tmp_path / "a.pdf", issued="12/14/2026 12:30:00 PM")
    book = load_diarios(tmp_path)
    assert [len(d.rows) for d in book.diarios] == [3]
    assert "0 rows gone, 2 new" in book.notes[0]


def test_a_ph_number_used_by_two_units_publishes_nothing(tmp_path):
    _pdf(tmp_path / "a.pdf", [ROWS[0], ("02/10/2025", "2/C", "402", "10/2025", ["001 EXPENSAS COMUNES"], "1.00", "1101.00")], closing="1101.00")
    book = load_diarios(tmp_path)
    assert book.diarios == [] and book.problems


def _r(day, unidad, importe, concepto="EXPENSAS COMUNES", codigo="001"):
    return DiarioRow(fecha=day, unidad=unidad, ph=1 if unidad else None, codigo=codigo, concepto=concepto, importe=importe, saldo=0, page=1)


def _d(*rows):
    return Diario(period="2025-10", saldo_inicial=0, saldo_final=0, rows=list(rows))


def test_split_lines_and_internal_movements_are_not_differences():
    d = _d(_r("2025-10-01", "2/A", 90), _r("2025-10-01", "2/A", 10, "CTA OBRA", "345"), _r("2025-10-01", "2/A", 5, "Gastos Cobranza", "808"),
           _r("2025-10-01", None, -5, "recupero gastos de cobranza", None), _r("2025-10-01", None, -30, "E.P.E.C. (fact. 1)", "303"),
           _r("2025-10-01", None, -20, "E.P.E.C. (fact. 2)", "303"), _r("2025-10-01", None, 7, "SUELDO (diferencia)", "051"))  # fmt: skip
    liq = Liquidacion(
        period="2025-10",
        lines=[LiquidacionLine(rubro="R", concepto="E.P.E.C.", importe=50), LiquidacionLine(rubro="R", concepto="SUELDO", importe=-7)],
        resumen=Resumen(items=[ResumenItem(concepto="EXPENSAS COMUNES", importe=90, tipo="ingreso"),
                               ResumenItem(concepto="recupero gastos de cobranza", importe=5, tipo="ingreso")]),
        fondo=Fondo(items=[ResumenItem(concepto="345 CTA OBRA", importe=10, tipo="ingreso")]),
    )  # fmt: skip
    assert against_liquidacion(d, liq) == []
    liq.lines[0].importe = 40
    assert len(against_liquidacion(d, liq)) == 1


def test_bank_match_explains_single_credits_and_batches():
    d = _d(_r("2025-10-01", "2/A", 60), _r("2025-10-01", "2/A", 40, "CTA OBRA"), _r("2025-10-03", "2/B", 100.5),
           _r("2025-10-03", "2/C", 33), _r("2025-10-04", "2/D", 77))  # fmt: skip
    (m,) = bank_match([d], [(date(2025, 10, 1), 100.0), (date(2025, 10, 6), 133.5), (date(2025, 10, 9), 5.0)])
    assert (m.recibos, m.recibido, m.creditos) == (4, 310.5, 3)
    assert (m.sin_credito, m.sin_credito_importe) == (1, 77.0)  # no credit explains it
    assert (m.sin_recibo, m.sin_recibo_importe) == (1, 5.0)


def _ln(i, importe, text, period="2025-10"):
    return LineRef(i, period, importe, text, None)


def test_each_gasto_finds_its_ledger_entries():
    d = _d(_r("2025-10-01", "2/A", 90), _r("2025-10-02", None, -50, "JARDINERIA (mes 10)", "322"), _r("2025-10-03", None, -50, "DISPENSER AGUA (mes 10)", "328"),
           _r("2025-10-04", None, -30, "E.P.E.C. (vto. 10)", "303"), _r("2025-10-05", None, -20.5, "E.P.E.C. (vto. 10)", "303"),
           _r("2025-10-06", None, 7, "SUELDO (diferencia)", "051"), _r("2025-10-07", None, 0, "PINTURA", "274"))  # fmt: skip
    lines = [_ln(1, 50, "DISPENSER AGUA mes 10"), _ln(2, 50, "JARDINERIA mes 10"), _ln(3, 50.5, "E.P.E.C. vto. 10"), _ln(4, -7, "SUELDO diferencia"),
             _ln(5, 49, "JARDINERIA mes 10"), _ln(6, 0, "PINTURA"), _ln(7, -90, "EXPENSAS COMUNES"), _ln(8, 50, "JARDINERIA", "2025-11")]  # fmt: skip
    found = {lid: [i for i, _ in rows] for lid, rows in match_lines([d], lines).items()}
    # Equal amounts by their text, a split gasto by its sum; never a near amount, income or another month.
    assert found == {1: [2], 2: [1], 3: [3, 4], 4: [5]}
    sql = "\n".join(_diario_sql([d], lines))
    assert sql.count("INSERT INTO diario_gastos") == 5
    report = "\n".join(unpaid_report([d], lines[:5], {1, 2}, {"2025-10"}))
    assert "3 gastos" in report and "2 en el libro" in report and "NO ESTÁ EN EL LIBRO" in report and "DISPENSER" not in report
