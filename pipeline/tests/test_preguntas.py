import json

import pytest

from alas3.preguntas import check, sentences, ste_report, words
from alas3.publish import _preguntas_sql
from alas3.schemas import Pregunta, PreguntaLink, Preguntas


def _p(**kw) -> Pregunta:
    base = dict(
        id="fotocopias", fecha="2026-12-07", pregunta="¿Es real?", resumen="Sí. Es un cargo fijo de $ 3.000."
    )
    return Pregunta(**{**base, **kw})


def test_sentences_do_not_split_on_amounts_or_ids():
    assert sentences("Son $ 36.000 en 2025-09. Ver observación 2026-07-02.") == [
        "Son $ 36.000 en 2025-09.",
        "Ver observación 2026-07-02.",
    ]
    assert words("Son $ 36.000 en total.") == 5


def test_check_refuses_external_links_and_unpublished_observations():
    data = Preguntas(preguntas=[_p(
        links=[PreguntaLink(label="ok", to="/gastos?q=FOTOCOPIAS"), PreguntaLink(label="x", to="/evil"),
               PreguntaLink(label="obs", to="/observaciones#obs-2026-01-01")],
        observaciones=["2026-07-02", "nope"])])  # fmt: skip
    problems = check(data, {"2026-07-02"})
    assert len(problems) == 3
    assert (
        any("/evil" in p for p in problems)
        and any("2026-01-01" in p for p in problems)
        and any("nope" in p for p in problems)
    )
    with pytest.raises(ValueError):
        PreguntaLink(label="x", to="https://example.com")


def test_ste_report_flags_long_sentences():
    long = " ".join(["palabra"] * 30) + "."
    assert ste_report(Preguntas(preguntas=[_p(puntos=["Corta."])])) == []
    out = ste_report(Preguntas(preguntas=[_p(puntos=[long])]))
    assert any("30 words" in o for o in out) and any("only" in o for o in out)


def test_preguntas_sql_replaces_and_redacts():
    data = Preguntas(
        preguntas=[_p(puntos=["CUIL 20-12345678-6 del proveedor."], observaciones=["2026-07-02"])]
    )
    sql = "\n".join(_preguntas_sql(data, {"2026-07-02"}))
    assert sql.startswith("DELETE FROM preguntas;")
    assert "INSERT INTO preguntas" in sql and "20-12345678-6" not in sql
    with pytest.raises(SystemExit):
        _preguntas_sql(Preguntas(preguntas=[_p(observaciones=["x"])]), set())


def test_ticket_hora_accepts_a_time_or_a_span_only():
    from alas3.schemas import Ticket

    assert Ticket(page_nos=[1], hora="16:09-16:16").hora == "16:09-16:16"
    assert Ticket(page_nos=[1], hora="09:05").hora == "09:05"
    for bad in ("24:00", "9:05", "16:09 a 16:16", "16:60"):
        with pytest.raises(ValueError):
            Ticket(page_nos=[1], hora=bad)


def test_vista_is_one_of_the_live_tables():
    assert _p(vista="taxis-encargado").vista == "taxis-encargado"
    with pytest.raises(ValueError):
        _p(vista="otra-cosa")


def test_recibidas_are_published_and_votes_never_touched():
    sql = "\n".join(_preguntas_sql(Preguntas(preguntas=[_p(recibidas=["12@20261210140312"])]), set()))
    assert '["12@20261210140312"]' in sql and "pregunta_votes" not in sql
    for bad in ("12", "12@2026-12-10", "x@20261210140312"):
        with pytest.raises(ValueError):
            _p(recibidas=[bad])


def test_recibidas_report_lists_only_unanswered_questions_and_no_keys(monkeypatch):
    from alas3 import preguntas

    rows = [
        {"ref": "1@20261210140312", "created_at": "2026-12-10 14:03:12", "body": "¿Ya\nrespondida?", "votos": 9},
        {"ref": "2@20261210150000", "created_at": "2026-12-10 15:00:00", "body": "¿Y la\n\x9bbomba?", "votos": 3},
    ]
    asked = []
    monkeypatch.setattr(
        preguntas.wrangler,
        "d1_command",
        lambda sql, local: asked.append((sql, local)) or json.dumps([{"results": rows}]),
    )
    out = preguntas.recibidas_report(Preguntas(preguntas=[_p(recibidas=["1@20261210140312"])]), True)
    assert "2@20261210150000  2026-12-10  3 votes  ¿Y la bomba?" in out and "respondida" not in out
    [(sql, local)] = asked
    assert local and not any(k in sql for k in ("author_key", "voter_key", "access_code_id"))
