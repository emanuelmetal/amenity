"""Declared income against the bank and against what was billed: `alas3 ingresos`.

validate.py and balance.py only check the administrator's papers against each other. This
compares them with two outside figures, month by month:

1. the bank: the income and expenses of the liquidaciones (operating account + fund) with the
   credits and debits of the account statement. Money that is in the books but not in the
   account has no record we can check (cash? another account?): a question, not an accusation.
2. what was billed: "TOTAL EXPENSAS PRORRATEADAS" of one month is due the next one, so it is
   compared with the "EXPENSAS COMUNES" the next liquidación declares as collected.

Totals per month only: who paid is never read (bank.py keeps credits as one number). Read-only:
prints a report. It never fails `alas3 validate`: a gap is for the administrator to explain.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .balance import Balance, norm
from .liquidacion import AMOUNT, parse_amount
from .schemas import BankStatement, Liquidacion, ResumenItem

_PRORRATEADAS = re.compile(rf"TOTAL\s+EXPENSAS\s+PRORRATEADAS\s*:?\s*(?P<amount>{AMOUNT})", re.I)


@dataclass
class Month:
    """One month. Bank figures are None without a statement; `emitido` is what was billed the
    month before (due this month), None when that liquidación is not on file."""

    period: str
    entra: float
    sale: float
    saldo: float | None
    intereses: float  # income of the fund that is not a payment by the owners: shown apart
    expensas: float
    emitido: float | None = None
    banco_entra: float | None = None
    banco_sale: float | None = None
    banco_saldo: float | None = None
    banco_propio: float = 0.0


def prorrateadas(text: str) -> float | None:
    m = _PRORRATEADAS.search(text)
    return parse_amount(m["amount"]) if m else None


def _sum(items: list[ResumenItem], *words: str) -> float:
    return sum(i.importe for i in items if i.tipo == "ingreso" and any(w in norm(i.concepto) for w in words))


def build(
    months: list[str],
    liqs: dict[str, Liquidacion],
    statements: dict[str, BankStatement],
    emitidas: dict[str, float],
) -> list[Month]:
    """`emitidas`: month of the liquidación -> its "TOTAL EXPENSAS PRORRATEADAS"."""
    out = []
    for p in months:
        liq = liqs.get(p)
        if liq is None or liq.resumen is None or liq.resumen.ingresos is None or liq.total is None:
            continue
        r, fondo = liq.resumen, liq.fondo.items if liq.fondo else []
        # Not money that came in: the recovery of collection costs (the same amount is an outflow)
        # and what the operating account passed to the fund (already counted when collected).
        recupero = _sum(r.items, "RECUPERO")
        pase = _sum(fondo, "FONDO CORRIENTE")
        intereses = _sum(fondo, "INTERES")
        fondo_in = sum(i.importe for i in fondo if i.tipo == "ingreso") - pase - intereses
        saldos = [r.saldo_final, liq.fondo.saldo_final if liq.fondo else 0.0]
        y, m = map(int, p.split("-"))
        prev = f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"
        row = Month(
            period=p,
            entra=round(r.ingresos - recupero + fondo_in, 2),
            sale=round(liq.total + sum(i.importe for i in fondo if i.tipo == "egreso"), 2),
            saldo=None if None in saldos else round(sum(saldos), 2),  # type: ignore[arg-type]
            intereses=round(intereses, 2),
            expensas=round(_sum(r.items, "EXPENSAS COMUNES"), 2),
            emitido=emitidas.get(prev),
        )
        if s := statements.get(p):
            row.banco_entra = round(s.creditos - s.creditos_propios, 2)
            row.banco_sale, row.banco_saldo, row.banco_propio = s.debitos, s.saldo_final, s.creditos_propios
        out.append(row)
    return out


def load(months: list[str]) -> list[Month]:
    from .extract import load_extract, raw_text
    from .ingest import load_manifests
    from .schemas import Comprobantes

    liqs: dict[str, Liquidacion] = {}
    statements: dict[str, BankStatement] = {}
    emitidas: dict[str, float] = {}
    for m in load_manifests():
        if m.kind not in ("liquidacion", "comprobantes"):
            continue
        e = load_extract(m)
        if isinstance(e, Liquidacion):
            liqs[e.period] = e
            text = "\n".join(raw_text(m, p.page_no) for p in m.pages if not p.restricted)
            if (v := prorrateadas(text)) is not None:
                emitidas[e.period] = v
        elif isinstance(e, Comprobantes):
            for s in e.bank:
                if s.desde[:7] != s.hasta[:7]:
                    continue  # not one calendar month: cannot be compared
                if s.desde[:7] in statements:
                    raise ValueError(f"{m.source_name}: a second bank statement for {s.desde[:7]}")
                statements[s.desde[:7]] = s
    return build(months, liqs, statements, emitidas)


def _n(v: float | None) -> str:
    return "—" if v is None else f"{v:,.0f}".replace(",", ".")


def _row(label: str, *cells: str) -> str:
    return f"  {label:<8}" + "".join(f"{c:>14}" for c in cells)


def report(rows: list[Month], balance: Balance | None = None) -> list[str]:
    out = ["== Ingresos: libros, banco y lo emitido =="]
    if not rows:
        return [*out, "No hay liquidaciones de este ejercicio."]
    out.append("Libros = liquidación + fondo, sin recuperos, pases internos ni intereses. Banco = sin plazo fijo ni pases propios.")
    out.append(_row("", "entra libros", "entra banco", "diferencia", "sale libros", "sale banco", "diferencia", "saldo libros", "saldo banco"))
    both = []
    for r in rows:
        if r.banco_entra is None or r.banco_sale is None:
            out.append(_row(r.period, _n(r.entra), "sin resumen", "—", _n(r.sale), "sin resumen", "—", _n(r.saldo), "—"))
            continue
        both.append(r)
        out.append(_row(r.period, _n(r.entra), _n(r.banco_entra), _n(r.entra - r.banco_entra), _n(r.sale),
                        _n(r.banco_sale), _n(r.sale - r.banco_sale), _n(r.saldo), _n(r.banco_saldo)))  # fmt: skip
    if both:
        e, be = sum(r.entra for r in both), sum(r.banco_entra or 0 for r in both)
        s, bs = sum(r.sale for r in both), sum(r.banco_sale or 0 for r in both)
        out.append(_row("total", _n(e), _n(be), _n(e - be), _n(s), _n(bs), _n(s - bs)))
        out.append(f"En los {len(both)} meses con resumen bancario, {_pct(e - be, e)} de lo que entra y {_pct(s - bs, s)} de lo que sale "
                   "según los libros no pasa por la cuenta.")  # fmt: skip
    for r in rows:
        if r.banco_propio:
            out.append(f"  • {r.period}: $ {_n(r.banco_propio)} acreditados de fondos propios (plazo fijo o pase), no contados.")
        if r.intereses:
            out.append(f"  • {r.period}: $ {_n(r.intereses)} de intereses ingresados al fondo, no contados.")

    out += ["", "Expensas comunes: emitido el mes anterior y cobrado en el mes"]
    out.append(_row("", "emitido", "cobrado", "diferencia"))
    for r in rows:
        out.append(_row(r.period, _n(r.emitido), _n(r.expensas), _n(None if r.emitido is None else r.emitido - r.expensas)))
    known = [r for r in rows if r.emitido is not None]
    em, co = sum(r.emitido or 0 for r in known), sum(r.expensas for r in known)
    out.append(_row("total", _n(em), _n(co), _n(em - co)))
    if missing := [r.period for r in rows if r.emitido is None]:
        out.append(f"Sin la liquidación anterior no se sabe lo emitido para: {', '.join(missing)} (fuera del total).")
    if balance is not None:
        cred = next((v for k, v in balance.cierre.items() if norm(k).startswith("CREDITOS")), None)
        if cred is not None:
            out.append(f"Créditos por expensas a cobrar al cierre de {balance.hasta}, según el balance: $ {_n(cred)}.")
    return out


def _pct(part: float, whole: float) -> str:
    return f"{100 * part / whole:.1f} %".replace(".", ",") if whole else "—"
