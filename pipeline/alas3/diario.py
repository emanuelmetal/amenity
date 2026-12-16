"""The administrator's "Libro diario" (data/inbox/diario/*.pdf, one listing per month): `alas3 diario`.

Every receipt (date, unit, P.H. number, month it pays, concept) and every expense, with a running
balance. It is checked here against itself, the liquidaciones and the bank.

Privacy (owner decisions 2026-12-15):
- The rows are published with unit and P.H. number, never with a name. A few rows print the owner's
  name ("Unidad: 400 1/A | <name>"): it is dropped while parsing, and schemas.DiarioRow refuses what
  may be left of one. The PDF is never ingested, uploaded or indexed.
- `bank_match` pairs receipts with bank credits in memory and returns totals per month only. Equal
  amounts are interchangeable and a SIRO batch can split in more than one way, so a pair is not
  evidence about a unit: never report, store or publish one.

Fail closed: a month with an unreadable row, a balance that does not add up or an unknown unit is
reported and not published.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from rapidfuzz import fuzz

from . import bank, config
from .balance import norm
from .schemas import Diario, DiarioRow, Liquidacion

CENT = 0.005
UNITS = {f"{f}/{d}" for f in range(1, 18) for d in {1: "BD", 17: "AC"}.get(f, "ABCD")}  # the 64 apartments
OTHER_UNITS = {"C. 209"}  # not an apartment; pays expensas with its own number
SALDO_A_FAVOR = "Saldo a favor en cobranzas"
# The only concepts a receipt may carry, and the only texts without account code (norm()). An
# allowlist, so a new layout cannot publish an owner's name: an unknown one holds the month back
# until a person reads the PDF and adds it here.
UNIT_CONCEPTS = {norm(s) for s in (
    "EXPENSAS COMUNES", "C.Extraordinaria", "CTA INVERSION OBRA EXPLANADA", "Mant. carpinteria balcones", "PUNITORIOS MENSUALES",
    "Recargo Pago Fuera Término", "Gastos Cobranza", "Obra Subsuelo", "MULTA ESPACIOS COMUNES", "MULTA POR VIOLAC/REGL.",
    "Multa por violacion Reglam.", "Repar. a cargo unidad", "Cargo mudanza", SALDO_A_FAVOR,
)}  # fmt: skip
PLAIN_CONCEPTS = {norm(s) for s in (
    "recupero gastos de cobranza", "pasado a fondo de obra", "ingreso de fondo corriente para obra", "Intereses FCI macro",
    "Ajuste Intereses PF Roela", "Obra cochera",
)}  # fmt: skip
_UNIT_TEXT = re.compile(r"\b4\d{2}\s+\d{1,2}\s*/\s*[A-D]\b")  # "403 2/B": the P.H. number next to its unit

_NUM = re.compile(r"^-?\d+\.\d{2}$")
_PERIOD = re.compile(r"Período:\s*(\d{2})/(\d{4})")
_EMITIDO = re.compile(r"Emisión:\s*(\d{1,2})/(\d{1,2})/(\d{4})\s+(\d{1,2}):(\d{2}):(\d{2})\s*([AP]M)")
_DATE = re.compile(r"^(\d{2})/(\d{2})/(\d{4})$")
_MONTH = re.compile(r"^(\d{2})/(\d{4})$")
_OWNER = re.compile(r"^Unidad:\s*(\d+)\s+(\S+)\s*\|")
_CODE = re.compile(r"^(\d{3})\s+(.*)$")
# Left edge (points) of the columns: fecha, unidad, P.H., período, concepto, importe.
_COLS = (("fecha", 30, 90), ("unidad", 90, 135), ("ph", 135, 170), ("periodo", 170, 212), ("concepto", 212, 430))


class DiarioError(ValueError):
    pass


def _row(page: int, saldo: float, words: list[tuple]) -> DiarioRow:
    ordered = sorted(words, key=lambda w: (round(w[1]), w[0]))
    col = {name: " ".join(w[4] for w in ordered if lo <= w[0] < hi) for name, lo, hi in _COLS}
    amounts = [w[4] for w in ordered if w[0] >= 430]
    d = _DATE.match(col["fecha"])
    if not d or len(amounts) != 1 or not _NUM.match(amounts[0]):
        raise DiarioError("date or amount not readable")
    concepto, unidad, ph = col["concepto"].strip(), col["unidad"] or None, col["ph"] or None
    if m := _OWNER.match(concepto):
        ph, unidad, concepto = m[1], m[2], SALDO_A_FAVOR
    codigo = None
    if m := _CODE.match(concepto):
        codigo, concepto = m[1], m[2].strip()
    per = None
    if col["periodo"]:
        m = _MONTH.match(col["periodo"])
        if not m:
            raise DiarioError("month not readable")
        per = f"{m[2]}-{m[1]}"
    if ph is not None and not ph.isdigit():
        raise DiarioError("P.H. number not readable")
    return DiarioRow(
        fecha=f"{d[3]}-{d[2]}-{d[1]}", unidad=unidad, ph=int(ph) if ph else None, periodo=per, codigo=codigo,
        concepto=concepto, importe=float(amounts[0]), saldo=saldo, page=page,
    )  # fmt: skip


def file_period(path: Path) -> str | None:
    import pymupdf

    with pymupdf.open(path) as doc:
        found = {(m[2], m[1]) for page in doc if (m := _PERIOD.search(page.get_text()))}
    return "-".join(found.pop()) if len(found) == 1 else None


def parse_diario(path: Path) -> Diario:
    """Rows are anchored on the SALDO column: a wrapped concept is printed half a line above and
    below its row, so every word belongs to the nearest balance."""
    import pymupdf

    period = emitido = inicial = final = None
    rows: list[DiarioRow] = []
    with pymupdf.open(path) as doc:
        for n, page in enumerate(doc, 1):
            words, text = page.get_text("words"), page.get_text()
            m = _PERIOD.search(text)
            heads = [w[3] for w in words if w[4] == "CONCEPTO"]
            if not m or not heads:
                raise DiarioError(f"page {n}: not a Libro diario")
            if period not in (None, f"{m[2]}-{m[1]}"):
                raise DiarioError(f"page {n}: another month")
            period = f"{m[2]}-{m[1]}"
            if e := _EMITIDO.search(text):  # month/day/year, 12-hour clock
                hour = int(e[4]) % 12 + (12 if e[7] == "PM" else 0)
                emitido = f"{e[3]}-{int(e[1]):02d}-{int(e[2]):02d} {hour:02d}:{e[5]}:{e[6]}"
            foot = min((w[1] for w in words if w[4].startswith("Emisión")), default=page.rect.height)
            body = [w for w in words if min(heads) - 2 < w[1] < foot - 1]
            anchors = [(w[1], float(w[4]), []) for w in body if w[2] > 560 and _NUM.match(w[4])]
            if not anchors:
                raise DiarioError(f"page {n}: no rows")
            for w in body:
                if w[2] > 560 and _NUM.match(w[4]):
                    continue
                y, _, own = min(anchors, key=lambda a: abs(a[0] - w[1]))
                if abs(y - w[1]) > 16:
                    raise DiarioError(f"page {n}: text that belongs to no row")
                own.append(w)
            for _, saldo, own in anchors:
                label = " ".join(w[4] for w in sorted(own, key=lambda w: (round(w[1]), w[0])))
                if label.startswith("SALDO INICIAL AL"):
                    inicial = saldo
                elif label.startswith("SALDO AL FINAL"):
                    final = saldo
                else:
                    try:
                        rows.append(_row(n, saldo, own))
                    except ValueError:
                        # Without the row's text: it may name an owner.
                        raise DiarioError(f"page {n}: row {len(rows) + 1} cannot be read") from None
    if period is None or inicial is None or final is None:
        raise DiarioError("opening or closing balance not found")
    return Diario(period=period, emitido=emitido, saldo_inicial=inicial, saldo_final=final, rows=rows)


def check(d: Diario) -> list[str]:
    """Why this month cannot be published; empty when it can. Never names a unit's owner."""
    out, saldo = [], d.saldo_inicial
    for i, r in enumerate(d.rows, 1):
        if abs(saldo + r.importe - r.saldo) > CENT:
            out.append(f"row {i} (page {r.page}): the balance differs by {r.saldo - saldo - r.importe:.2f}")
        saldo = r.saldo
        if r.unidad is not None and r.unidad not in UNITS | OTHER_UNITS:
            out.append(f"row {i} (page {r.page}): unknown unit")
        if (r.unidad is None) != (r.ph is None):
            out.append(f"row {i} (page {r.page}): unit without P.H. number, or the other way round")
        # Never print the text: it is refused because it may name an owner.
        plain = re.sub(r"\s*\d{2}/\d{4}$", "", norm(r.concepto))
        if r.unidad is not None:
            known = plain in UNIT_CONCEPTS
        elif r.codigo is None:
            known = plain in PLAIN_CONCEPTS
        else:
            known = not _UNIT_TEXT.search(f"{r.codigo} {norm(r.concepto)}")
        if not known:
            out.append(f"row {i} (page {r.page}): unknown concept, it may name an owner (read the PDF)")
    if abs(saldo - d.saldo_final) > CENT:
        out.append(f"the closing balance differs by {d.saldo_final - saldo:.2f}")
    return out


@dataclass
class Book:
    diarios: list[Diario] = field(default_factory=list)  # usable months, oldest first
    problems: list[str] = field(default_factory=list)  # months left out, and why
    notes: list[str] = field(default_factory=list)  # replaced issues, gaps


def load_diarios(folder: Path | None = None) -> Book:
    """The usable months of data/inbox/diario/. A month sent twice keeps the latest issue."""
    folder = folder or config.INBOX / "diario"
    book = Book()
    by_period: dict[str, list[Diario]] = defaultdict(list)
    unreadable: set[str] = set()  # held back: an older issue of the month must not pass for the current one
    for p in sorted(folder.glob("*.pdf")):
        try:
            d = parse_diario(p)
        except DiarioError as e:
            month = file_period(p)
            book.problems.append(f"{p.name} ({month or 'unknown month: an older issue may be in use'}): {e}")
            if month:
                unreadable.add(month)
            continue
        by_period[d.period].append(d)
    phs: dict[str, Counter[int]] = defaultdict(Counter)
    for period in sorted(set(by_period) - unreadable):
        *old, d = sorted(by_period[period], key=lambda d: d.emitido or "")
        for o in old:
            a, b = (Counter((r.fecha, r.unidad, r.concepto, r.importe) for r in x.rows) for x in (o, d))
            if a != b:
                book.notes.append(
                    f"{period}: issued again on {d.emitido}: {(a - b).total()} rows gone, {(b - a).total()} new"
                )
        if bad := check(d):
            book.problems += [f"{period}: {x}" for x in bad]
            continue
        if book.diarios and abs(book.diarios[-1].saldo_final - d.saldo_inicial) > CENT:
            book.notes.append(f"{period}: does not start at the closing balance of {book.diarios[-1].period}")
        book.diarios.append(d)
        for r in d.rows:
            if r.unidad and r.ph:
                phs[r.unidad][r.ph] += 1
    used = Counter(ph for c in phs.values() for ph in c)
    if bad_units := [u for u, c in phs.items() if len(c) > 1 or any(used[ph] > 1 for ph in c)]:
        book.problems.append(f"{len(bad_units)} units without one P.H. number of their own: nothing can be published")
        book.diarios = []
    return book


# ---- Against the liquidaciones ----------------------------------------------------------------

# Not income or an expense of the month: the recovery of collection costs (in and out) and what
# the operating account passes to the fund. The liquidación prints them in other places.
_INTERNAL = ("GASTOS COBRANZA", "RECUPERO GASTOS", "PASADO A FONDO", "INGRESO DE FONDO CORRIENTE")
_UNIT_SUFFIX = re.compile(r"\s+\d{1,2}\s?[A-D]$")


def _concept(s: str) -> str:
    """"168 MANO DE OBRA (detalle)" and "MANO DE OBRA" are the same concept."""
    s = re.sub(r"^\d{3}\s+", "", s.split("(")[0].strip())
    s = _UNIT_SUFFIX.sub("", norm(s)).strip()
    return "SALDO A FAVOR" if s.startswith(("SALDO A FAVOR", "SALDOS A FAVOR")) else s


def is_income(r: DiarioRow) -> bool:
    """A positive row without unit but with an account code is an expense adjusted down."""
    return r.importe > 0 and (r.unidad is not None or r.codigo is None)


def totals(d: Diario) -> tuple[dict[str, float], dict[str, float]]:
    """(income, expenses) by concept, internal movements left out."""
    inc: dict[str, float] = defaultdict(float)
    out: dict[str, float] = defaultdict(float)
    for r in d.rows:
        k = _concept(r.concepto)
        if k.startswith(_INTERNAL):
            continue
        if is_income(r):
            inc[k] += r.importe
        else:
            out[k] -= r.importe
    return inc, out


def against_liquidacion(d: Diario, liq: Liquidacion) -> list[str]:
    """Concepts whose month total is not the same in both."""
    inc, out = totals(d)
    l_inc: dict[str, float] = defaultdict(float)
    l_out: dict[str, float] = defaultdict(float)
    for i in (liq.resumen.items if liq.resumen else []) + (liq.fondo.items if liq.fondo else []):
        k = _concept(i.concepto)
        if i.tipo == "ingreso" and not k.startswith(_INTERNAL):
            l_inc[k] += i.importe
    for ln in liq.lines:
        l_out[_concept(ln.concepto)] += ln.importe
    diffs = []
    for what, a, b in (("ingreso", inc, l_inc), ("gasto", out, l_out)):
        for k in sorted(set(a) | set(b)):
            if abs(a.get(k, 0) - b.get(k, 0)) > 0.01:
                diffs.append(f"{what} {k}: libro $ {_n(a.get(k, 0))}, liquidación $ {_n(b.get(k, 0))}")
    return diffs


# ---- Against each gasto ------------------------------------------------------------------------


def match_lines(diarios: list[Diario], lines) -> dict[int, list[tuple[int, DiarioRow]]]:
    """The ledger entries (position in the month, row) of each liquidación line (match.LineRef).

    Same month and exact amount, equal amounts told apart by their text; else the entries of one
    concept that add up to the line (a gasto paid in parts). Never a near amount. The ledger and
    the liquidación are the same administrator's books: a match says that the gasto was recorded,
    NOT that it was paid. It never counts as payment evidence."""
    out: dict[int, list[tuple[int, DiarioRow]]] = {}
    by_month = defaultdict(list)
    for ln in lines:
        by_month[ln.period].append(ln)
    for d in diarios:
        free = {i: r for i, r in enumerate(d.rows) if not is_income(r) and abs(r.importe) > CENT}
        month = by_month.get(d.period, [])
        pairs = [
            (-fuzz.token_set_ratio(norm(ln.text), norm(r.concepto)), n, i)
            for n, ln in enumerate(month)
            for i, r in free.items()
            if abs(ln.importe + r.importe) < CENT
        ]
        for _, n, i in sorted(pairs):
            if month[n].id not in out and i in free:
                out[month[n].id] = [(i, free.pop(i))]
        for ln in month:
            if ln.id in out:
                continue
            groups = defaultdict(list)
            for i, r in free.items():
                groups[norm(r.concepto)].append(i)
            sums = [g for g in groups.values() if len(g) > 1 and abs(sum(free[i].importe for i in g) + ln.importe) < CENT]
            if len(sums) == 1:
                out[ln.id] = [(i, free.pop(i)) for i in sums[0]]
    return out


_cache: tuple[tuple, list[Diario]] | None = None


def ledger_parts(lines) -> dict[int, list[float]]:
    """Line id -> amounts of its ledger entries, for match.match_payments. The PDFs take seconds to
    read and the review server asks on every request: read again only when a file changes."""
    global _cache
    files = sorted((config.INBOX / "diario").glob("*.pdf"))
    key = tuple((str(p), (s := p.stat()).st_mtime_ns, s.st_size) for p in files)
    if _cache is None or _cache[0] != key:
        _cache = (key, load_diarios().diarios)
    return parts_of(match_lines(_cache[1], lines))


def parts_of(found: dict[int, list[tuple[int, DiarioRow]]]) -> dict[int, list[float]]:
    return {lid: [-r.importe for _, r in rows] for lid, rows in found.items()}


def unpaid_report(diarios: list[Diario], lines, paid: set[int], statements: set[str]) -> list[str]:
    """Gastos without a confirmed bank payment (months with a statement), with their ledger dates."""
    found = match_lines(diarios, lines)
    out = ["", "Gastos sin pago bancario, en el libro diario (muestra que se registraron, no que se pagaron):"]
    for d in diarios:
        if d.period not in statements:
            continue
        open_ = sorted((ln for ln in lines if ln.period == d.period and ln.id not in paid), key=lambda ln: -ln.importe)
        n = sum(1 for ln in open_ if ln.id in found)
        out.append(f"  {d.period}: {len(open_)} gastos, $ {_n(sum(ln.importe for ln in open_))}; {n} en el libro")
        for ln in open_:
            when = " + ".join(
                r.fecha + (f" ($ {_n(-r.importe)})" if len(found[ln.id]) > 1 else "") for _, r in found.get(ln.id, [])
            )
            out.append(f"      {_n(ln.importe):>14}  {ln.text[:60]:<60}  {when or 'NO ESTÁ EN EL LIBRO'}")
    return out


# ---- Against the bank (totals only) -------------------------------------------------------------


@dataclass
class BankMonth:
    """Receipts by the month of the ledger; credits by the month of the bank."""

    period: str
    recibos: int = 0
    recibido: float = 0.0
    sin_credito: int = 0  # receipts no bank credit explains: an estimate, off either way
    sin_credito_importe: float = 0.0
    creditos: int = 0
    creditos_importe: float = 0.0
    sin_recibo: int = 0  # credits no group of receipts explains
    sin_recibo_importe: float = 0.0


MAX_SUMS = 100_000  # a batch with more combinations than this is left unexplained


def _split(amount: int, receipts: list[tuple[int, int]]) -> list[int] | None:
    """Some receipts (key, cents) that add up to `amount`, or None."""
    sums: dict[int, tuple[int, ...]] = {0: ()}
    for key, cents in receipts:
        for s, keys in list(sums.items()):
            if s + cents <= amount and s + cents not in sums:
                sums[s + cents] = (*keys, key)
        if amount in sums:
            return list(sums[amount])
        if len(sums) > MAX_SUMS:
            return None
    return None


def bank_match(diarios: list[Diario], credits: list[tuple[date, float]]) -> list[BankMonth]:
    """How much of what the ledger received the bank also shows. What a unit paid on one day is one
    receipt. First one credit for one receipt (± $ 1, closest date), then each credit left (a
    collection batch) as a sum of receipts of that day and up to a week before."""
    groups: dict[tuple[str, date, str], int] = defaultdict(int)
    for d in diarios:
        for r in d.rows:
            if r.unidad and r.importe > 0:
                groups[d.period, date.fromisoformat(r.fecha), r.unidad] += round(r.importe * 100)
    recs = [(p, day, cents) for (p, day, _), cents in groups.items()]
    creds = sorted((day, round(v * 100)) for day, v in credits)
    free, left = set(range(len(recs))), set(range(len(creds)))
    for days in (0, 1, 3, 6):
        for c in sorted(left):
            day, cents = creds[c]
            near = [
                (abs((day - recs[g][1]).days), g)
                for g in free
                if abs(recs[g][2] - cents) <= 100 and abs((day - recs[g][1]).days) <= days
            ]
            if near:
                free.discard(min(near)[1])
                left.discard(c)
    for c in sorted(left, key=lambda c: creds[c][1]):
        day, cents = creds[c]
        for back in (0, 1, 2, 3, 4, 5, 7):
            near_ = [(g, recs[g][2]) for g in sorted(free) if 0 <= (day - recs[g][1]).days <= back]
            if found := _split(cents, near_):
                free -= set(found)
                left.discard(c)
                break
    out = {d.period: BankMonth(d.period) for d in diarios}
    for g, (p, _, cents) in enumerate(recs):
        m = out[p]
        m.recibos, m.recibido = m.recibos + 1, m.recibido + cents / 100
        if g in free:
            m.sin_credito, m.sin_credito_importe = m.sin_credito + 1, m.sin_credito_importe + cents / 100
    for c, (day, cents) in enumerate(creds):
        if m := out.get(day.isoformat()[:7]):
            m.creditos, m.creditos_importe = m.creditos + 1, m.creditos_importe + cents / 100
            if c in left:
                m.sin_recibo, m.sin_recibo_importe = m.sin_recibo + 1, m.sin_recibo_importe + cents / 100
    return list(out.values())


def load_credits(months: set[str]) -> tuple[list[tuple[date, float]], list[str]]:
    """Owners' credits of those months, from the private text of the statements. Used only in memory.
    A month whose rows do not add up to its statement's total is left out and reported."""
    from .extract import load_extract
    from .ingest import doc_dir, load_manifests
    from .schemas import Comprobantes

    by_month: dict[str, list[tuple[date, float]]] = defaultdict(list)
    total: dict[str, float] = defaultdict(float)
    for m in load_manifests():
        if m.kind != "comprobantes":
            continue
        e = load_extract(m)
        if not isinstance(e, Comprobantes):
            continue
        for s in e.bank:
            total[s.desde[:7]] += s.creditos - s.creditos_propios
        for f in sorted((doc_dir(m) / "raw").glob("p*.bank.txt")):
            for line in f.read_text().splitlines():
                r = bank._ROW.match(line.strip())
                if r and bank.money(r["importe"]) > 0 and r["codigo"] not in bank.OWN_CREDIT_CODES:
                    day = bank.iso(r["fecha"])
                    by_month[day[:7]].append((date.fromisoformat(day), bank.money(r["importe"])))
    out, warnings = [], []
    for p in sorted(months):
        if p not in total or abs(sum(v for _, v in by_month[p]) - total[p]) > CENT:
            warnings.append(f"{p}: no usable bank statement; left out of the bank match")
            continue
        out += by_month[p]
    return out, warnings


# ---- Report -------------------------------------------------------------------------------------


def _n(v: float) -> str:
    return f"{v:,.2f}".replace(",", "\0").replace(".", ",").replace("\0", ".")


def report(desde: str | None = None) -> str:
    """Totals only: no unit and no name."""
    from .extract import load_extract
    from .ingest import load_manifests

    book = load_diarios()
    ds = [d for d in book.diarios if desde is None or d.period >= desde]
    out = ["== Libro diario =="]
    out += [f"  ! {p}" for p in book.problems] + [f"  • {n}" for n in book.notes]
    if not ds:
        return "\n".join([*out, "No hay meses para revisar."]) + "\n"
    have = {d.period for d in ds}
    y, m = map(int, ds[0].period.split("-"))
    while (p := f"{y}-{m:02d}") < ds[-1].period:
        if p not in have:
            out.append(f"  ! falta el libro de {p}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    out.append(f"{len(ds)} meses, {sum(len(d.rows) for d in ds)} renglones: todos los saldos coinciden con la cuenta.")

    liqs = {}
    for mf in load_manifests():
        if mf.kind == "liquidacion" and isinstance(e := load_extract(mf), Liquidacion):
            liqs[e.period] = e
    out += ["", "Contra las liquidaciones (por concepto, sin movimientos internos):"]
    for d in ds:
        q = liqs.get(d.period)
        if q is None:
            out.append(f"  {d.period}: falta la liquidación")
            continue
        diffs = against_liquidacion(d, q)
        saldo = ""
        if q.resumen and q.resumen.saldo_final is not None:
            total = q.resumen.saldo_final + ((q.fondo.saldo_final or 0) if q.fondo else 0)
            saldo = f" (saldo final: el libro tiene $ {_n(total - d.saldo_final)} menos)"
        out.append(f"  {d.period}: {'coincide' if not diffs else f'{len(diffs)} diferencias'}{saldo}")
        out += [f"      {x}" for x in diffs]

    from .match import AUTO, collect, collect_movements, match_payments
    from .review import sync_cheque_decisions

    manifests = load_manifests()
    lines = collect(manifests)[0]
    movements, lookup = collect_movements(manifests)
    pay = match_payments(lines, movements, sync_cheque_decisions(lookup), ledger_parts(lines))
    paid = {x.line_id for x in pay if x.status == "verified" or (x.status == "auto" and x.score >= AUTO)}
    out += unpaid_report(ds, lines, paid, {m.period for m in movements if lookup[m.id].mv.kind != "cheque"})

    credits, warnings = load_credits(have)
    skip = {w[:7] for w in warnings}
    rows = [r for r in bank_match([d for d in ds if d.period not in skip], credits)]
    out += ["", "Contra el banco (totales; el reparto por unidad es aproximado y no se informa):"]
    out += [f"  ! {w}" for w in warnings]
    out.append(f"  {'':<8}{'recibos':>9}{'importe':>18}{'banco':>18}{'diferencia':>18}{'sin crédito':>13}{'importe':>18}{'créd. sin explicar':>20}")
    for r in rows:
        out.append(f"  {r.period:<8}{r.recibos:>9}{_n(r.recibido):>18}{_n(r.creditos_importe):>18}"
                   f"{_n(r.recibido - r.creditos_importe):>18}{r.sin_credito:>13}{_n(r.sin_credito_importe):>18}{r.sin_recibo:>20}")  # fmt: skip
    a, b = sum(r.recibido for r in rows), sum(r.creditos_importe for r in rows)
    n, k = sum(r.creditos for r in rows), sum(r.sin_recibo for r in rows)
    out.append(f"  {'total':<8}{sum(r.recibos for r in rows):>9}{_n(a):>18}{_n(b):>18}{_n(a - b):>18}")
    out.append(f"  {n - k} de {n} créditos del banco se explican con recibos del libro. Es una estimación: algunos coinciden por azar.")
    return "\n".join(out) + "\n"
