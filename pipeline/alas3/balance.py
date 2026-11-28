"""The administrator's yearly "Balance de Gastos y Cobranzas" (data/inbox/balances/*.pdf).

It is the ejercicio's summary (CCyC art. 2067 e): income and expenses of the operating account,
expenses by rubro and concepto, the reserve / works fund and the closing position. Parsed from
the PDF's text with word positions (amounts are right-aligned in their column), used only for
the year-close check (`alas3 ejercicio`): never published.

Checks: its own arithmetic, continuity with the previous balance, and that its expenses are
exactly the liquidaciones of its months (by concepto, and the fund's).
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from itertools import combinations
from pathlib import Path

from .config import INBOX, WORK

AMOUNT = re.compile(r"^-?\d{1,3}(\.\d{3})*,\d{2}$")
CENT = 0.01


def money(s: str) -> float:
    return float(s.replace(".", "").replace(",", "."))


def norm(s: str) -> str:
    """Concepto key: upper case, no accents, single spaces ("Impermeabilización" = "IMPERMEABILIZACION")."""
    s = unicodedata.normalize("NFD", s.upper())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", s).strip()


@dataclass
class Fund:
    nombre: str = ""
    saldo_inicial: float = 0.0
    ingresos: list[tuple[str, float]] = field(default_factory=list)
    egresos: list[tuple[str, float]] = field(default_factory=list)
    saldo_final: float = 0.0


@dataclass
class Rubro:
    nombre: str
    total: float
    items: list[tuple[str, float]] = field(default_factory=list)
    detalles: dict[str, str] = field(default_factory=dict)  # concepto -> the "Detalle Gastos" column


@dataclass
class Balance:
    source: str
    desde: str = ""  # YYYY-MM
    hasta: str = ""
    saldo_inicial: float = 0.0
    ingresos: list[tuple[str, float]] = field(default_factory=list)
    egresos: list[tuple[str, float]] = field(default_factory=list)  # besides "Total de Gastos"
    total_gastos: float = 0.0
    saldo_final: float = 0.0
    rubros: list[Rubro] = field(default_factory=list)
    total_detalle: float = 0.0
    fondo: Fund = field(default_factory=Fund)
    cierre: dict[str, float] = field(default_factory=dict)
    reemplaza: list[Balance] = field(default_factory=list)  # earlier versions of the same period, oldest first

    def months(self) -> list[str]:
        y, m = map(int, self.desde.split("-"))
        out = []
        while f"{y}-{m:02d}" <= self.hasta:
            out.append(f"{y}-{m:02d}")
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        return out


def _lines(path: Path) -> list[tuple[str, list[tuple[float, float]], list[tuple[float, float, str]]]]:
    """Each text line as (label, [(amount, right edge x)], [(left x, right x, word)] of the label), in reading order."""
    import pymupdf

    out = []
    with pymupdf.open(path) as doc:
        for page in doc:
            rows: dict[int, list] = defaultdict(list)
            for w in page.get_text("words"):
                rows[round(w[1] / 3)].append(w)
            for y in sorted(rows):
                # "$21.790.411,25": the currency sign can be glued to the amount.
                ws = [(*w[:4], w[4].lstrip("$") or "$", *w[5:]) for w in sorted(rows[y], key=lambda w: w[0])]
                label = " ".join(w[4] for w in ws if not AMOUNT.match(w[4]) and w[4] != "$")
                amounts = [(money(w[4]), w[2]) for w in ws if AMOUNT.match(w[4])]
                words = [(w[0], w[2], w[4]) for w in ws if not AMOUNT.match(w[4]) and w[4] != "$"]
                out.append((label.strip(), amounts, words))
    return out


def _col(x: float, cols: dict[str, float]) -> str:
    return min(cols, key=lambda k: abs(cols[k] - x))


def parse_balance(path: Path) -> Balance:
    b = Balance(source=path.name)
    section = None
    cols: dict[str, float] = {}
    rubro: Rubro | None = None
    last: list | None = None  # the row a label-only continuation line belongs to
    detalle_x: float | None = None  # left edge of the "Detalle Gastos" column, when the balance has one
    for label, amounts, words in _lines(path):
        up = norm(label)
        if m := re.search(r"PERIODOS (\d{2})/(\d{4}) Y EL (\d{2})/(\d{4})", up):
            if not b.desde:
                b.desde, b.hasta = f"{m[2]}-{m[1]}", f"{m[4]}-{m[3]}"
            section = "detalle" if up.startswith("DETALLE") else "resumen"
            continue
        if up.startswith(("PAGINA", "ESTUDIO", "DAMASO", "E-MAIL", "DIRECCION:", "COMPLEJO EDILICIO")) or not (label or amounts):
            continue  # page footer and the letterhead, repeated on every page
        if up.startswith("FONDO DE") and not amounts:
            # "FONDO DE RESERVA  INGRESOS  EGRESOS" is one line: the label is the fund's name.
            name = re.sub(r"\s*INGRESOS\s+EGRESOS\s*$", "", label)
            section, b.fondo.nombre, cols = "fondo", name, {"ingreso": 495.0, "egreso": 585.0}
            continue
        if section in (None, "fin"):
            if section == "fin" and amounts:
                b.cierre[label] = amounts[0][0]
            continue
        if not amounts:
            if section == "resumen" and "Ingreso" in label.split():
                cols = {"ingreso": 470.0, "egreso": 580.0}
            elif section == "detalle" and "Tot.Rubro" in label:
                cols = {"item": 360.0, "rubro": 540.0, "pct": 585.0}
                # The cut: halfway between "Concepto Gastos" and "Detalle" (the headers are centred).
                i = next((i for i, (_, _, w) in enumerate(words) if w == "Detalle"), 0)
                detalle_x = (words[i - 1][1] + words[i][0]) / 2 if i else None
            elif section == "fondo" and "INGRESOS" in up:
                cols = {"ingreso": 495.0, "egreso": 585.0}
            elif last is not None and section != "resumen":
                last[0] = f"{last[0]} {label}"  # "INTERVENCION GASISTA" + "MATRICULADO"
            continue
        if section == "resumen":
            value, x = amounts[0]
            if up.startswith(("SALDO INICIAL", "DEFICIT INICIAL")):
                b.saldo_inicial = value
            elif up.startswith("TOTAL DE GASTOS"):
                b.total_gastos = value
            elif up.startswith("SALDO FINAL"):
                b.saldo_final = value
            else:
                (b.ingresos if _col(x, cols or {"ingreso": 470.0, "egreso": 580.0}) == "ingreso" else b.egresos).append(
                    (label, value)
                )
        elif section == "detalle":
            if up.startswith("TOTAL DE GASTOS DEL PERIODO"):
                b.total_detalle = max(v for v, _ in amounts)
                section, last = "between", None
                continue
            kept = [(v, x) for v, x in amounts if _col(x, cols) != "pct"]
            value, x = kept[0]
            if _col(x, cols) == "rubro":
                rubro = Rubro(label, value)
                b.rubros.append(rubro)
                last = None
            elif rubro is not None:
                # "Impermeabilización terraza | Mano de obra y materiales": concepto | detalle columns.
                name = " ".join(w for x, _, w in words if detalle_x is None or x < detalle_x) or label
                det = " ".join(w for x, _, w in words if detalle_x is not None and x >= detalle_x)
                row = [name, value]
                rubro.items.append(row)  # type: ignore[arg-type]
                if det:
                    rubro.detalles[name] = det
                last = row
        elif section == "fondo":
            value, x = amounts[0]
            if up.startswith("SALDO INICIAL"):
                b.fondo.saldo_inicial = value
            elif up.startswith("SALDO FINAL"):
                b.fondo.saldo_final = value
                section = "fin"
            else:
                side = b.fondo.ingresos if _col(x, cols) == "ingreso" else b.fondo.egresos
                side.append((label, value))
    for r in b.rubros:
        r.items = [(str(n), float(v)) for n, v in r.items]
    return b


def load_balances(folder: Path | None = None) -> list[Balance]:
    """The balances in data/inbox/balances/, oldest period first.

    A period sent more than once (the administrator re-issues a corrected balance) keeps the
    latest file (file names start with the upload time); the earlier ones go in `reemplaza`."""
    folder = folder or INBOX / "balances"
    by_period: dict[tuple[str, str], list[Balance]] = defaultdict(list)
    for p in sorted(folder.glob("*.pdf")):
        b = parse_balance(p)
        by_period[(b.hasta, b.desde)].append(b)
    out = []
    for key in sorted(by_period):
        *old, cur = by_period[key]
        cur.reemplaza = old
        out.append(cur)
    return out


def changes(old: Balance, new: Balance) -> list[str]:
    """What a re-issued balance changed: amounts and names of the resumen, conceptos and fund."""
    out = []
    for what, a, b in (("saldo inicial", old.saldo_inicial, new.saldo_inicial), ("total de gastos", old.total_gastos, new.total_gastos),
                       ("saldo final", old.saldo_final, new.saldo_final), ("saldo final del fondo", old.fondo.saldo_final, new.fondo.saldo_final)):  # fmt: skip
        if not _close(a, b):
            out.append(f"{what}: {_m(a)} → {_m(b)}")
    if old.fondo.nombre != new.fondo.nombre:
        out.append(f"el fondo se llama {new.fondo.nombre} (antes {old.fondo.nombre})")

    def side(rows: list[tuple[str, float]]) -> dict[str, float]:
        d: dict[str, float] = defaultdict(float)
        for k, v in rows:
            d[norm(k)] += v
        return d

    for what, a, b in (("ingreso", side(old.ingresos), side(new.ingresos)), ("egreso", side(old.egresos), side(new.egresos)),
                       ("gasto", side([i for r in old.rubros for i in r.items]), side([i for r in new.rubros for i in r.items])),
                       ("fondo", side(old.fondo.ingresos + old.fondo.egresos), side(new.fondo.ingresos + new.fondo.egresos))):  # fmt: skip
        for k in sorted(set(a) | set(b)):
            if k not in b:
                out.append(f"{what} {k} {_m(a[k])}: ya no figura")
            elif k not in a:
                out.append(f"{what} {k} {_m(b[k])}: nuevo")
            elif not _close(a[k], b[k]):
                out.append(f"{what} {k}: {_m(a[k])} → {_m(b[k])}")
    return out


def _close(a: float, b: float) -> bool:
    return abs(a - b) <= CENT


def _m(v: float) -> str:
    s = f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"$ {s}"


def arithmetic(b: Balance) -> list[str]:
    """Problems in the balance's own sums (empty = it adds up)."""
    out = []
    ing, egr = sum(v for _, v in b.ingresos), sum(v for _, v in b.egresos)
    expected = round(b.saldo_inicial + ing - egr - b.total_gastos, 2)
    if not _close(expected, b.saldo_final):
        out.append(f"saldo inicial + ingresos − egresos = {_m(expected)}, pero el saldo final dice {_m(b.saldo_final)}")
    rubros = round(sum(r.total for r in b.rubros), 2)
    if not _close(rubros, b.total_gastos):
        out.append(f"los rubros suman {_m(rubros)} y el total de gastos es {_m(b.total_gastos)}")
    for r in b.rubros:
        s = round(sum(v for _, v in r.items), 2)
        if not _close(s, r.total):
            out.append(f"rubro {r.nombre}: sus conceptos suman {_m(s)} y el total del rubro es {_m(r.total)}")
    f = b.fondo
    if f.nombre:
        fe = round(f.saldo_inicial + sum(v for _, v in f.ingresos) - sum(v for _, v in f.egresos), 2)
        if not _close(fe, f.saldo_final):
            out.append(f"{f.nombre}: saldo inicial + ingresos − egresos = {_m(fe)}, pero el saldo final dice {_m(f.saldo_final)}")
    c = {norm(k): v for k, v in b.cierre.items()}
    disp = next((v for k, v in c.items() if k.startswith("SALDO DISPONIBLE")), None)
    if disp is not None and not _close(disp, b.saldo_final + f.saldo_final):
        out.append(f"saldo disponible {_m(disp)} ≠ saldo final {_m(b.saldo_final)} + fondo {_m(f.saldo_final)}")
    activo = next((v for k, v in c.items() if k.startswith("TOTAL DEL ACTIVO")), None)
    parts = [v for k, v in c.items() if k.startswith(("SALDO DISPONIBLE", "CREDITOS", "BIENES DE USO"))]
    if activo is not None and not _close(activo, sum(parts)):
        out.append(f"el total del activo {_m(activo)} no es la suma de sus partes {_m(sum(parts))}")
    deudas = next((v for k, v in c.items() if k.startswith("DEUDAS")), None)
    result = next((v for k, v in c.items() if k.startswith("INTEGRACION")), None)
    if None not in (activo, deudas, result) and not _close(result, activo - deudas):  # type: ignore[operator]
        out.append(f"el resultado {_m(result)} no es activo − deudas {_m(activo - deudas)}")  # type: ignore[operator]
    if len(b.months()) != 12:
        out.append(f"abarca {len(b.months())} meses ({b.desde} a {b.hasta}), no 12")
    return out


def continuity(prev: Balance, cur: Balance) -> list[str]:
    """What does not carry over from one ejercicio to the next."""
    out = []
    if not _close(prev.saldo_final, cur.saldo_inicial):
        out.append(f"saldo final {prev.hasta} {_m(prev.saldo_final)} ≠ saldo inicial {cur.desde} {_m(cur.saldo_inicial)} "
                   f"(diferencia {_m(cur.saldo_inicial - prev.saldo_final)})")  # fmt: skip
    if prev.fondo.nombre and not _close(prev.fondo.saldo_final, cur.fondo.saldo_inicial):
        out.append(f"{prev.fondo.nombre} final {_m(prev.fondo.saldo_final)} ≠ {cur.fondo.nombre} inicial "
                   f"{_m(cur.fondo.saldo_inicial)} (diferencia {_m(cur.fondo.saldo_inicial - prev.fondo.saldo_final)})")  # fmt: skip
    months = prev.months()
    if cur.desde in months:
        out.append(f"el mes {cur.desde} está en los dos balances")
    return out


def _concept_totals(b: Balance, liquidaciones: dict) -> tuple[dict[str, float], dict[str, float], float]:
    """(liquidaciones by concepto, balance by concepto, liquidaciones paid from the fund)."""
    lines: dict[str, float] = defaultdict(float)
    fund = 0.0
    for p in b.months():
        for ln in liquidaciones[p].lines:
            if ln.fondo:
                fund += ln.importe
            else:
                lines[norm(ln.concepto)] += ln.importe
    bal: dict[str, float] = defaultdict(float)
    for r in b.rubros:
        for name, v in r.items:
            bal[norm(name)] += v
    return lines, bal, fund


def _regroup(lines: dict[str, float], bal: dict[str, float]) -> list[tuple[str, list[str]]]:
    """Balance conceptos that are liquidación conceptos renamed or added together.

    A balance concepto whose surplus over the liquidaciones is exactly the sum of conceptos the
    balance does not show at all (fewest first, up to 4) absorbed them: ("SAC", ["2° SAC"]) is a
    rename, ("IMPERMEABILIZACION TERRAZA", ["MANO DE OBRA TRABAJO DE"]) a merge. Ambiguous sums are
    left as differences."""
    orphans = sorted(k for k, v in lines.items() if v > CENT and abs(bal.get(k, 0.0)) <= CENT)
    found: list[tuple[str, list[str]]] = []
    candidates: dict[str, int] = defaultdict(int)  # orphan -> balance conceptos it could explain
    for k in sorted(bal):
        surplus = round(bal[k] - lines.get(k, 0.0), 2)
        if surplus <= CENT:
            continue
        for n in range(1, min(len(orphans), 4) + 1):
            hits = [c for c in combinations(orphans, n) if _close(round(sum(lines[x] for x in c), 2), surplus)]
            for c in hits:
                for x in c:
                    candidates[x] += 1
            if len(hits) == 1:
                found.append((k, list(hits[0])))
            if hits:
                break
    # A concepto that could explain two balance lines explains neither: left as differences.
    return [(k, src) for k, src in found if all(candidates[x] == 1 for x in src)]


def regroupings(b: Balance, liquidaciones: dict) -> list[str]:
    """The conceptos the balance renamed or merged, described (empty without every liquidación)."""
    if any(p not in liquidaciones for p in b.months()):
        return []
    lines, bal, _ = _concept_totals(b, liquidaciones)
    out = []
    for k, src in _regroup(lines, bal):
        parts = [f"{x} {_m(lines[x])}" for x in src]
        if lines.get(k, 0.0) > CENT:
            parts.insert(0, f"{k} {_m(lines[k])}")
            out.append(f"{k} {_m(bal[k])} agrupa {' + '.join(parts)}")
        else:
            out.append(f"{k} {_m(bal[k])} = {' + '.join(parts)} de las liquidaciones (otro nombre)")
    return out


def reconcile(b: Balance, liquidaciones: dict) -> tuple[list[str], list[str]]:
    """The balance's expenses against the liquidaciones of its months.

    Returns (problems, months without a liquidación). Lines paid from the fund (`fondo`) are
    compared with the fund's expenses, the rest with the balance's conceptos; conceptos renamed or
    merged exactly (`regroupings`) are not problems."""
    have = [p for p in b.months() if p in liquidaciones]
    missing = [p for p in b.months() if p not in liquidaciones]
    if not have:
        return [], missing
    if missing:
        return [f"faltan las liquidaciones de {', '.join(missing)}: no se puede conciliar"], missing
    lines, bal, fund = _concept_totals(b, liquidaciones)
    explained = {k for k, src in _regroup(lines, bal) for k in (k, *src)}
    out = []
    for k in sorted(set(lines) | set(bal)):
        if k not in explained and not _close(lines.get(k, 0.0), bal.get(k, 0.0)):
            out.append(f"{k}: liquidaciones {_m(lines.get(k, 0.0))}, balance {_m(bal.get(k, 0.0))}")
    total = round(sum(lines.values()), 2)
    if not _close(total, b.total_gastos):
        out.append(f"total de gastos: liquidaciones {_m(total)}, balance {_m(b.total_gastos)}")
    fund_out = round(sum(v for _, v in b.fondo.egresos), 2)
    if b.fondo.nombre and not _close(round(fund, 2), fund_out):
        out.append(f"gastos pagados con el fondo: liquidaciones {_m(fund)}, balance {_m(fund_out)}")
    return out, missing


# ---- Rows for the balance page -------------------------------------------------------------

SECCIONES = ("ingreso", "egreso", "gasto", "fondo_ingreso", "fondo_egreso")


@dataclass
class BalanceRow:
    """One line of the balance, opened up into the liquidación conceptos behind it."""

    key: str  # "<seccion>:<norm(concepto)>", stable across re-issues (balance_notes.json keys)
    seccion: str
    rubro: str | None
    orden: int
    concepto: str
    detalle: str | None
    importe: float
    liquidaciones: float  # what the liquidaciones of its months add up to for it
    origen: list[dict] = field(default_factory=list)  # [{concepto, importe, tipo}] behind it
    meses: list[dict] = field(default_factory=list)  # [{period, importe}]
    line_ids: list[int] = field(default_factory=list)  # expense lines (gastos and fund outflows)


_UNIT_SUFFIX = re.compile(r"\s+\d{1,2}\s?[A-Da-d]$")  # "MULTA POR VIOLAC/REGL. 6 D": no unit next to a fine
_PAREN = re.compile(r"\s*\(.*\)\s*$")  # "(Arq. ...)", "(Perez Pablo- obra)": who, never shown here
_CODE = re.compile(r"^(\d{3})\s+")


def _clean(name: str) -> str:
    return _UNIT_SUFFIX.sub("", _PAREN.sub("", name)).strip()


def _key(label: str) -> str:
    return norm(_clean(label))


def _fund_key(label: str) -> str:
    """Fund conceptos by account code ("168 …" in the balance = "168 … (detalle)" monthly)."""
    m = _CODE.match(label)
    return m[1] if m else norm(_clean(label))


@dataclass
class _Src:
    nombre: str
    tipo: str
    meses: dict[str, float] = field(default_factory=lambda: defaultdict(float))
    line_ids: list[int] = field(default_factory=list)

    @property
    def total(self) -> float:
        return round(sum(self.meses.values()), 2)


def _build(seccion_of, entries, srcs: dict[str, _Src], keyf, start: int, rubro_of=None, detalle_of=None) -> list[BalanceRow]:
    lines = {k: s.total for k, s in srcs.items()}
    bal: dict[str, float] = defaultdict(float)
    for name, v in entries:
        bal[keyf(name)] += v
    absorbed = dict(_regroup(lines, bal))
    out = []
    for i, (name, v) in enumerate(entries):
        k = keyf(name)
        keys = ([k] if k in srcs else []) + absorbed.get(k, [])
        meses: dict[str, float] = defaultdict(float)
        origen: dict[tuple[str, str], float] = defaultdict(float)
        ids: list[int] = []
        for x in keys:
            s = srcs[x]
            for p, a in s.meses.items():
                meses[p] += a
            origen[(_clean(s.nombre), s.tipo)] += s.total
            ids += s.line_ids
        sec = seccion_of(name)
        out.append(BalanceRow(
            key=f"{sec}:{k}", seccion=sec,
            rubro=rubro_of(name) if rubro_of else None, orden=start + i, concepto=_clean(name),
            detalle=detalle_of(name) if detalle_of else None, importe=v,
            liquidaciones=round(sum(meses.values()), 2),
            origen=[{"concepto": c, "importe": round(a, 2), "tipo": t} for (c, t), a in origen.items()],
            meses=[{"period": p, "importe": round(a, 2)} for p, a in sorted(meses.items())], line_ids=ids,
        ))  # fmt: skip
    return out


def rows(b: Balance, liquidaciones: dict, line_ids: dict[str, list[int]] | None = None) -> list[BalanceRow]:
    """Every balance line with the liquidación conceptos, months and expense lines behind it.

    `liquidaciones`: period -> Liquidacion; `line_ids`: period -> ids of its lines in order
    (ids.expense_line_ids). Ingresos/egresos come from each month's resumen (either side: the
    balance moves "Gastos Cobranza" across), gastos from the lines, the fund by account code."""
    line_ids = line_ids or {}
    resumen: dict[str, _Src] = {}
    gastos: dict[str, _Src] = {}
    fondo: dict[str, _Src] = {}
    for p in b.months():
        liq = liquidaciones.get(p)
        if liq is None:
            continue
        ids = line_ids.get(p) or [None] * len(liq.lines)
        for it in liq.resumen.items if liq.resumen else []:
            s = resumen.setdefault(_key(it.concepto), _Src(it.concepto, it.tipo))
            s.meses[p] += it.importe
        code_of: dict[str, str] = {}
        for it in liq.fondo.items if liq.fondo else []:
            k = _fund_key(it.concepto)
            s = fondo.setdefault(k, _Src(it.concepto, it.tipo))
            s.meses[p] += it.importe
            code_of[norm(_CODE.sub("", _clean(it.concepto)))] = k
        for ln, lid in zip(liq.lines, ids, strict=True):
            if ln.fondo:
                k = code_of.get(norm(ln.concepto))
                if k and lid is not None:
                    fondo[k].line_ids.append(lid)
                continue
            s = gastos.setdefault(_key(ln.concepto), _Src(ln.concepto, "gasto"))
            s.meses[p] += ln.importe
            if lid is not None:
                s.line_ids.append(lid)
    ing = {n for n, _ in b.ingresos}
    out = _build(lambda n: "ingreso" if n in ing else "egreso", b.ingresos + b.egresos, resumen, _key, 0)
    rubro_of = {n: r.nombre for r in b.rubros for n, _ in r.items}
    detalle_of = {n: d for r in b.rubros for n, d in r.detalles.items()}
    items = [i for r in b.rubros for i in r.items]
    out += _build(lambda n: "gasto", items, gastos, _key, len(out), rubro_of.get, detalle_of.get)
    fin = {n for n, _ in b.fondo.ingresos}
    out += _build(lambda n: "fondo_ingreso" if n in fin else "fondo_egreso", b.fondo.ingresos + b.fondo.egresos,
                  fondo, _fund_key, len(out))  # fmt: skip
    return out


NOTES = WORK / "balance_notes.json"


def load_notes(path: Path | None = None):
    from .schemas import BalanceNotes

    path = path or NOTES
    return BalanceNotes.model_validate_json(path.read_text()) if path.exists() else BalanceNotes()


def version_date(b: Balance) -> str | None:
    """Upload date from the file name ("20261126-085725-Balance….pdf" -> "2026-11-26")."""
    m = re.match(r"(\d{4})(\d{2})(\d{2})-", b.source)
    return f"{m[1]}-{m[2]}-{m[3]}" if m else None
