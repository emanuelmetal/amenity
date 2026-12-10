"""Invented data only: the real cash books live in data/work/salones.json."""

import pytest

from alas3 import config
from alas3.ingest import inbox_files
from alas3.publish import _salones_sql
from alas3.salones import control, lines, missing_folios, pending_photos, report
from alas3.schemas import Salon, SalonAsiento, Salones, SalonReserva

FOTO = "a" * 16
PAPEL = "b" * 16


def _a(fecha, tipo, importe, saldo, **kw) -> dict:
    key = "ingreso" if tipo in ("reserva", "otro_ingreso") else "egreso"
    return {"fecha": fecha, "tipo": tipo, key: importe, "saldo": saldo, **kw}


def _salon(*folios, reservas=(), **kw) -> Salon:
    return Salon.model_validate(
        {
            "nombre": "Quincho",
            "folios": [{"folio": n, "fotos": [FOTO], "asientos": rows} for n, rows in folios],
            "reservas": [{"foto": PAPEL, "origen": "planilla", "importe": 10, **r} for r in reservas],
            **kw,
        }
    )


def test_balance_differences_are_recorded_and_never_corrected():
    s = _salon(
        (
            1,
            [
                _a("2026-03-01", "reserva", 10, 10),
                _a("2026-03-01", "limpieza", 6, 5),  # should be 4
                _a("2026-03-02", "reserva", 10, None),  # blank in the book
                _a("2026-03-02", "limpieza", 6, 9),
            ],
        )
    )
    ls = lines("quincho", s)
    assert [(x.saldo, x.diferencia) for x in ls] == [(10, 0), (5, 1), (15, 0), (9, 0)]
    assert len({x.id for x in ls}) == 4 and lines("sum", s)[0].id != ls[0].id


def test_a_missing_folio_restarts_the_check():
    s = _salon((1, [_a("2026-03-01", "reserva", 10, 10)]), (3, [_a("2026-05-01", "limpieza", 6, 94)]))
    assert missing_folios(s) == [2]
    last = lines("quincho", s)[-1]
    assert last.tras_falta and last.diferencia == 0
    first = lines("quincho", _salon((2, [_a("2026-03-01", "reserva", 10, 500)])))[0]
    assert first.tras_falta and first.diferencia == 0


def test_bookings_are_anonymous():
    for tipo in ("reserva", "limpieza", "devolucion"):
        with pytest.raises(ValueError, match="anonymous"):
            SalonAsiento.model_validate(_a("2026-03-01", tipo, 10, 10, detalle="Fulana"))
    for texto in (
        "Reserva del 13C",
        'Arreglo 6º "D"',
        "Pago 4b",
        "13 c",
        "4 °b",
        "13-c",
        "unidad 45",
        "UF 12",
        "Depto. 7",
    ):
        with pytest.raises(ValueError, match="names a unit"):
            SalonAsiento.model_validate(_a("2026-03-01", "gasto", 10, 10, detalle=texto))
    ok = SalonAsiento.model_validate(
        _a("2026-03-01", "gasto", 10, 10, detalle="Varios (20/08/25 a 05/03/26)")
    )
    assert ok.detalle
    with pytest.raises(ValueError):
        SalonReserva.model_validate({"foto": PAPEL, "origen": "planilla", "nombre": "Fulana"})
    with pytest.raises(ValueError, match="detalle is required"):
        SalonAsiento.model_validate(_a("2026-03-01", "gasto", 10, 10))


def test_papers_match_one_booking_each_and_leave_out_the_fewest():
    s = _salon(
        (
            1,
            [
                _a("2026-03-05", "reserva", 10, 10),
                _a("2026-03-08", "reserva", 20, 30, cantidad=2),
                _a("2026-06-01", "reserva", 10, 40),
            ],
        ),
        reservas=[
            {"fecha": "2026-03-06"},  # only reaches 5/3 if the next one takes 8/3
            {"fecha": "2026-03-05", "estado": "anulada"},
            {"fecha": "2026-03-08"},
            {"fecha": "2026-03-09"},
            {"fecha": "2026-04-20"},  # paid, not in the book
            {"fecha": "2026-04-21", "estado": "sin_firma"},  # not signed, so not paid: not reported
            {"fecha": "2026-07-01"},  # later than the book
        ],
    )
    c = control("quincho", s)
    assert (c.con_papel, c.sin_papel, c.no_comparables) == (3, 1, 0)
    assert [str(r.fecha) for r in c.papeles_sin_asiento] == ["2026-04-20"]
    assert c.papeles_posteriores == 1


def test_paid_papers_go_first_and_undated_ones_are_not_compared():
    s = _salon(
        (1, [_a("2026-03-01", "reserva", 10, 10)]),
        reservas=[{"fecha": "2026-03-01", "estado": "sin_firma"}, {"fecha": "2026-03-01"}, {}],
    )
    c = control("quincho", s)
    assert (c.con_papel, c.papeles_sin_asiento, c.papeles_sin_fecha) == (1, [], 1)


def test_a_hand_set_link_must_point_to_a_free_booking():
    folio = (1, [_a("2026-03-05", "reserva", 10, 10), _a("2026-03-05", "limpieza", 6, 4)])
    assert control("quincho", _salon(folio, reservas=[{"asiento": "1.1"}])).con_papel == 1
    with pytest.raises(ValueError, match="1.2"):
        control("quincho", _salon(folio, reservas=[{"asiento": "1.2"}]))


def test_sql_has_no_photo_no_private_paper_and_redacts():
    s = _salon(
        (1, [_a("2026-03-05", "gasto", 10, -10, detalle="Arreglo CUIL 20-12345678-6")]),
        reservas=[{"fecha": "2026-03-01"}],
    )
    sql = "\n".join(_salones_sql(Salones(salones={"quincho": s}), set()))
    assert "INSERT INTO salon_movimientos" in sql and "'2025-09'" in sql  # the ejercicio
    for private in (FOTO, PAPEL, "20-12345678-6", "2026-03-01"):
        assert private not in sql
    assert "PRIVATE" in report(Salones(salones={"quincho": s}))
    with pytest.raises(SystemExit, match="not published"):
        _salones_sql(Salones(salones={"quincho": s.model_copy(update={"observaciones": ["x"]})}), set())


def test_salon_photos_are_never_ingested(tmp_path, monkeypatch):
    photo = tmp_path / "Salones" / "SUM" / "diario" / "IMG_1.jpg"
    photo.parent.mkdir(parents=True)
    photo.write_bytes(b"x")
    monkeypatch.setattr("alas3.ingest.INBOX", tmp_path)
    monkeypatch.setattr(config, "INBOX", tmp_path)
    assert inbox_files() == []
    assert pending_photos(Salones()) == ["SUM/diario/IMG_1.jpg"]
