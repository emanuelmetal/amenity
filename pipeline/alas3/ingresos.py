"""Declared income against the bank and against what was billed: `alas3 ingresos`.

validate.py and balance.py only check the administrator's papers against each other. This
compares them with two outside figures, month by month:

1. the bank: the income and expenses of the liquidaciones (operating account + fund) with the
   credits and debits of the account statement. Money that is in the books but not in the
   account has no record we can check (cash? another account?): a question, not an accusation.
2. what was billed: "TOTAL EXPENSAS PRORRATEADAS" of one month is due the next one, so it is
   compared with the "EXPENSAS COMUNES" the next liquidación declares as collected, discounting
   the change in the building's debt ("Importe Mora Edificio"). Only the CHANGE: the debt is a
   running balance, so subtracting all of it every month would count the same unpaid expensa
   again and again. The debt also includes cuotas extra, so this comparison is approximate.

Totals per month only: who paid is never read (bank.py keeps credits as one number), and of the
debt block only the building's total is, for the terminal report; it is not published. The Balance
page shows only declared income and bank credits per month (publish._ingresos_sql). It never fails `alas3 validate`: a gap is for the administrator to explain.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .balance import Balance, norm
from .liquidacion import AMOUNT, parse_amount
from .schemas import BankStatement, Liquidacion, ResumenItem

_PRORRATEADAS = re.compile(rf"TOTAL\s+EXPENSAS\s+PRORRATEADAS\s*:?\s*(?P<amount>{AMOUNT})", re.I)
_MORA = re.compile(rf"Importe[ \t]+Mora[ \t]+Edificio[ \t]*:?[ \t]*(?P<amount>{AMOUNT})", re.I)


@dataclass
class Month:
    """One month. Bank figures are None without a statement; `emitido` is what was billed the
    month before (due this month), None when that liquidación is not on file. `mora`: the
    building's total debt at the end of the month; `mora_cambio`: against the month before."""

    period: str
    entra: float | None  # None: the liquidación's own sums do not close, nothing of it is used
    sale: float | None
    saldo: float | None
    intereses: float  # income of the fund that is not a payment by the owners: shown apart
    expensas: float | None
    emitido: float | None = None
    mora: float | None = None
    mora_cambio: float | None = None
    banco_entra: float | None = None
    banco_sale: float | None = None
    banco_saldo: float | None = None
    banco_propio: float = 0.0

    @property
    def esperado(self) -> float | None:
        """Expensas that should have been collected: what was billed less the new debt."""
        if self.emitido is None or self.mora_cambio is None:
            return None
        return round(self.emitido - self.mora_cambio, 2)


def prorrateadas(text: str) -> float | None:
    m = _PRORRATEADAS.search(text)
    return parse_amount(m["amount"]) if m else None


def mora_total(text: str) -> float | None:
    """The building's total debt in a liquidación's text; nothing else of the debt block.
    None when it is missing, or printed twice with different amounts."""
    found = {parse_amount(m["amount"]) for m in _MORA.finditer(text)}
    return found.pop() if len(found) == 1 else None


def _read_mora(pdf: Path) -> float | None:
    """From the administrator's PDF, in memory: ingest strips the debt block from every stored text."""
    import pymupdf

    with pymupdf.open(pdf) as doc:
        return mora_total("\n".join(page.get_text(sort=True) for page in doc))


def _sum(items: list[ResumenItem], *words: str) -> float:
    return sum(i.importe for i in items if i.tipo == "ingreso" and any(w in norm(i.concepto) for w in words))


def build(
    months: list[str],
    liqs: dict[str, Liquidacion],
    statements: dict[str, BankStatement],
    emitidas: dict[str, float],
    moras: dict[str, float] | None = None,
    unreadable: set[str] | frozenset[str] = frozenset(),
) -> list[Month]:
    """`emitidas`: month of the liquidación -> its "TOTAL EXPENSAS PRORRATEADAS"; `moras`: month ->
    its "Importe Mora Edificio"; `unreadable`: months whose liquidación does not close: they keep a
    row without declared figures, so the gap is visible and never a wrong amount."""
    moras = moras or {}
    out = []
    for p in months:
        y, m = map(int, p.split("-"))
        prev = f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"
        liq = liqs.get(p)
        if p in unreadable:
            out.append(Month(p, None, None, None, 0.0, None, emitido=emitidas.get(prev), mora=moras.get(p)))
            continue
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
        row = Month(
            period=p,
            entra=round(r.ingresos - recupero + fondo_in, 2),
            sale=round(liq.total + sum(i.importe for i in fondo if i.tipo == "egreso"), 2),
            saldo=None if None in saldos else round(sum(saldos), 2),  # type: ignore[arg-type]
            intereses=round(intereses, 2),
            expensas=round(_sum(r.items, "EXPENSAS COMUNES"), 2),
            emitido=emitidas.get(prev),
            mora=moras.get(p),
        )
        if p in moras and prev in moras:
            row.mora_cambio = round(moras[p] - moras[prev], 2)
        if s := statements.get(p):
            row.banco_entra = round(s.creditos - s.creditos_propios, 2)
            row.banco_sale, row.banco_saldo, row.banco_propio = s.debitos, s.saldo_final, s.creditos_propios
        out.append(row)
    return out


def load(months: list[str] | None = None) -> list[Month]:
    """`months`: None for every month with a liquidación."""
    from .extract import load_extract, raw_text
    from .ingest import load_manifests
    from .review import _source
    from .schemas import Comprobantes
    from .validate import check_fondo, check_resumen

    unreadable: set[str] = set()
    repeated: set[str] = set()
    liqs: dict[str, Liquidacion] = {}
    statements: dict[str, BankStatement] = {}
    emitidas: dict[str, float] = {}
    moras: dict[str, float] = {}
    for m in load_manifests():
        if m.kind not in ("liquidacion", "comprobantes"):
            continue
        e = load_extract(m)
        if isinstance(e, Liquidacion):
            # A ledger that does not close may have an outflow read as income: use nothing of it.
            if e.total is None or check_resumen(e) or check_fondo(e):
                print(f"  ! {m.source_name}: its sums do not close (make validate); declared income left out")
                unreadable.add(e.period)
            liqs[e.period] = e
            text = "\n".join(raw_text(m, p.page_no) for p in m.pages if not p.restricted)
            if (v := prorrateadas(text)) is not None:
                emitidas[e.period] = v
            found = _source(m.work_dir_name)
            if found and (mora := _read_mora(found[1])) is not None:
                moras[e.period] = mora
            else:
                print(f"  ! {m.source_name}: the building's total debt could not be read")
        elif isinstance(e, Comprobantes):
            for s in e.bank:
                if s.desde[:7] != s.hasta[:7]:
                    continue  # not one calendar month: cannot be compared
                if s.desde[:7] in statements:
                    print(f"  ! {m.source_name}: a second bank statement for {s.desde[:7]}; its bank figures are left out")
                    repeated.add(s.desde[:7])
                statements[s.desde[:7]] = s
    for p in repeated:  # which one is right is for a person to say
        del statements[p]
    return build(sorted(liqs) if months is None else months, liqs, statements, emitidas, moras, unreadable)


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
        if r.entra is None or r.sale is None:
            out.append(_row(r.period, "no cierra", "—", "—", "no cierra", "—", "—", "—", "—"))
            continue
        if r.banco_entra is None or r.banco_sale is None:
            out.append(_row(r.period, _n(r.entra), "sin resumen", "—", _n(r.sale), "sin resumen", "—", _n(r.saldo), "—"))
            continue
        both.append(r)
        out.append(_row(r.period, _n(r.entra), _n(r.banco_entra), _n(r.entra - r.banco_entra), _n(r.sale),
                        _n(r.banco_sale), _n(r.sale - r.banco_sale), _n(r.saldo), _n(r.banco_saldo)))  # fmt: skip
    if both:
        e, be = sum(r.entra or 0 for r in both), sum(r.banco_entra or 0 for r in both)
        s, bs = sum(r.sale or 0 for r in both), sum(r.banco_sale or 0 for r in both)
        out.append(_row("total", _n(e), _n(be), _n(e - be), _n(s), _n(bs), _n(s - bs)))
        out.append(f"En los {len(both)} meses con resumen bancario, {_pct(e - be, e)} de lo que entra y {_pct(s - bs, s)} de lo que sale "
                   "según los libros no pasa por la cuenta.")  # fmt: skip
    for r in rows:
        if r.banco_propio:
            out.append(f"  • {r.period}: $ {_n(r.banco_propio)} acreditados de fondos propios (plazo fijo o pase), no contados.")
        if r.intereses:
            out.append(f"  • {r.period}: $ {_n(r.intereses)} de intereses ingresados al fondo, no contados.")

    out += ["", "Expensas comunes: emitido el mes anterior, menos lo que creció la deuda, contra lo declarado en el mes"]
    out.append(_row("", "emitido", "deuda", "cambio deuda", "debería", "declarado", "diferencia"))
    known = [r for r in rows if r.esperado is not None and r.expensas is not None]
    for r in rows:
        out.append(_row(r.period, _n(r.emitido), _n(r.mora), _n(r.mora_cambio), _n(r.esperado), _n(r.expensas),
                        _n(None if r.esperado is None or r.expensas is None else r.esperado - r.expensas)))  # fmt: skip
    es, co = sum(r.esperado or 0 for r in known), sum(r.expensas or 0 for r in known)
    out.append(_row("total", _n(sum(r.emitido or 0 for r in known)), "", _n(sum(r.mora_cambio or 0 for r in known)),
                    _n(es), _n(co), _n(es - co)))  # fmt: skip
    if missing := [r.period for r in rows if r not in known]:
        out.append(f"Falta la liquidación anterior u otro dato: no se puede calcular: {', '.join(missing)} (fuera del total).")
    out.append("La deuda puede incluir cuotas extra: la comparación es aproximada.")
    if balance is not None:
        cred = next((v for k, v in balance.cierre.items() if norm(k).startswith("CREDITOS")), None)
        if cred is not None:
            out.append(f"Créditos por expensas a cobrar al cierre de {balance.hasta}, según el balance: $ {_n(cred)}.")
    return out


def _pct(part: float, whole: float) -> str:
    return f"{100 * part / whole:.1f} %".replace(".", ",") if whole else "—"
