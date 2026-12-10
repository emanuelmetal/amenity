"""The "Salones" page (CLAUDE.md): the cash books of the Quincho and the SUM.

data/work/salones.json (schemas.Salones, git-ignored) is transcribed from the photos in
data/inbox/Salones/<salon>/{diario,reservas}. Owner decisions (2026-12-09): the photos are never
published, bookings are anonymous, and the booking papers are compared here in private: the site
gets only how many bookings of the book have their paper.

The book is never corrected: every line keeps the balance as written, and the difference with the
arithmetic (previous written balance + income - expense) is recorded next to it.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from . import config
from .ids import salon_asiento_id
from .schemas import Salon, SalonAsiento, Salones, SalonReserva

FOLDERS = {"quincho": "Quincho", "sum": "SUM"}  # data/inbox/Salones/<folder>
IMAGES = {".jpg", ".jpeg", ".png"}
MATCH_DAYS = 3  # a paper and its ledger line may differ this many days (date of use / of payment)
CENT = 0.005


def salones_file() -> Path:
    """Resolved on every call, so tests that point ALAS3_DATA elsewhere never read the real file."""
    return config.WORK / "salones.json"


def load_salones() -> Salones:
    path = salones_file()
    return Salones.model_validate_json(path.read_text()) if path.exists() else Salones()


@dataclass
class Line:
    id: int
    folio: int
    pos: int  # from 1, within the folio
    a: SalonAsiento
    saldo: float  # as written, or computed when the book leaves it blank
    diferencia: float  # written - expected; 0 when it agrees or cannot be checked
    tras_falta: bool = False  # first line after missing folios: its balance cannot be checked

    @property
    def ref(self) -> str:
        return f"{self.folio}.{self.pos}"


def lines(key: str, s: Salon) -> list[Line]:
    out: list[Line] = []
    prev: float | None = None
    prev_folio: int | None = None
    for f in s.folios:
        gap = f.folio != (prev_folio or 0) + 1  # also a book whose first folio is missing
        for pos, a in enumerate(f.asientos, 1):
            fresh = prev is None or (gap and pos == 1)
            if fresh:
                if a.saldo is None:
                    raise ValueError(f"{key} folio {f.folio}: the first line needs its written balance")
                saldo, dif = a.saldo, 0.0
                # The book starts at zero, unless its first line carries a balance over.
                if prev is None and not gap and a.tipo != "saldo_inicial":
                    dif = round(a.saldo - (a.ingreso - a.egreso), 2)
            else:
                expected = round(prev + a.ingreso - a.egreso, 2)
                saldo = expected if a.saldo is None else a.saldo
                dif = round(saldo - expected, 2)
            out.append(
                Line(salon_asiento_id(key, f.folio, pos), f.folio, pos, a, saldo, dif, gap and pos == 1)
            )
            prev = saldo
        prev_folio = f.folio
    return out


def missing_folios(s: Salon) -> list[int]:
    nums = [f.folio for f in s.folios]
    return sorted(set(range(1, max(nums) + 1)) - set(nums))


@dataclass
class Control:
    """Bookings of the book against the booking papers. Only the first three numbers are published."""

    con_papel: int = 0
    sin_papel: int = 0
    no_comparables: int = 0  # bookings outside the dates the papers cover
    reservas_sin_papel: list[Line] = field(default_factory=list)
    papeles_sin_asiento: list[SalonReserva] = field(default_factory=list)  # signed, no line in the book
    papeles_sin_fecha: int = 0  # paid, undated and not linked by hand: cannot be compared
    papeles_posteriores: int = 0  # dated after the last line of the book: not registered yet


def control(key: str, s: Salon) -> Control:
    """One paper per booking: first the hand-set links, then the same date, then up to MATCH_DAYS
    apart. The last step is a maximum matching, so a paper is left out only if no arrangement
    places it: the count of papers without a line is the lowest the dates allow."""
    c = Control()
    book = [ln for ln in lines(key, s) if ln.a.tipo == "reserva" for _ in range(ln.a.cantidad)]
    papers = [r for r in s.reservas if r.estado != "anulada" for _ in range(r.cantidad)]
    papers.sort(key=lambda r: r.estado != "pagada")  # paid ones choose first and are never displaced
    if not book or not papers:
        c.no_comparables = len(book)
        return c
    owner: dict[int, int] = {}  # book index -> paper index
    for i, r in enumerate(papers):
        if r.asiento and r.asiento != "ninguno":
            j = next((j for j, ln in enumerate(book) if ln.ref == r.asiento and j not in owner), None)
            if j is None:
                raise ValueError(
                    f"{key}: booking paper {r.foto} points to line {r.asiento}, not a free booking"
                )
            owner[j] = i
    fixed = set(owner)
    free = [i for i, r in enumerate(papers) if r.asiento is None and r.fecha]
    for i in free:
        j = next((j for j, ln in enumerate(book) if j not in owner and ln.a.fecha == papers[i].fecha), None)
        if j is not None:
            owner[j] = i

    def near(i: int) -> list[int]:
        d = [(abs((ln.a.fecha - papers[i].fecha).days), j) for j, ln in enumerate(book) if j not in fixed]
        return [j for days, j in sorted(d) if days <= MATCH_DAYS]

    def place(i: int, seen: set[int]) -> bool:
        for j in near(i):
            if j in seen:
                continue
            seen.add(j)
            if j not in owner or place(owner[j], seen):
                owner[j] = i
                return True
        return False

    for i in free:
        if i not in owner.values():
            place(i, set())

    placed = set(owner.values())
    last = max(ln.a.fecha for ln in lines(key, s))
    for i, r in enumerate(papers):
        if i in placed or r.estado != "pagada":
            continue
        if r.fecha is None and r.asiento is None:
            c.papeles_sin_fecha += 1
        elif r.fecha and r.fecha > last:
            c.papeles_posteriores += 1
        else:
            c.papeles_sin_asiento.append(r)
    dates = [r.fecha for r in papers if r.fecha]
    for j, ln in enumerate(book):
        if j in owner:
            c.con_papel += 1
        elif dates and min(dates) <= ln.a.fecha <= max(dates):
            c.sin_papel += 1
            c.reservas_sin_papel.append(ln)
        else:
            c.no_comparables += 1
    return c


def check(data: Salones, obs_ids: set[str]) -> list[str]:
    """Problems that block publishing."""
    return [
        f"{key}: observation {o} is not published"
        for key, s in data.salones.items()
        for o in s.observaciones
        if o not in obs_ids
    ]


def pending_photos(data: Salones) -> list[str]:
    """Photos in the inbox that the transcription does not use yet, or repeated ones."""
    out = []
    for key, folder in FOLDERS.items():
        s = data.salones.get(key)
        known = {h for f in s.folios for h in f.fotos} | {r.foto for r in s.reservas} if s else set()
        for p in sorted((config.INBOX / "Salones" / folder).glob("*/*")):
            if p.suffix.lower() in IMAGES and hashlib.sha256(p.read_bytes()).hexdigest()[:16] not in known:
                out.append(f"{folder}/{p.parent.name}/{p.name}")
    return out


def _m(v: float) -> str:
    return f"$ {v:,.2f}".replace(",", "·").replace(".", ",").replace("·", ".")


def report(data: Salones) -> str:
    out: list[str] = []
    for key, s in data.salones.items():
        ls = lines(key, s)
        c = control(key, s)
        out += [f"== {s.nombre} ==  {'verified' if s.verified else 'NOT verified by the owner'}"]
        out += [
            f"  {len(s.folios)} folios, {len(ls)} lines, {ls[0].a.fecha} to {ls[-1].a.fecha}, last balance {_m(ls[-1].saldo)}"
        ]
        if gaps := missing_folios(s):
            out += [f"  missing folios: {', '.join(map(str, gaps))}"]
        tot: Counter[str] = Counter()
        for ln in ls:
            tot[ln.a.tipo] += ln.a.ingreso - ln.a.egreso
        out += ["  " + ", ".join(f"{k} {_m(v)}" for k, v in tot.items())]
        difs = [ln for ln in ls if abs(ln.diferencia) > CENT]
        out += [
            f"  {len(difs)} lines whose balance does not agree, net {_m(sum(ln.diferencia for ln in difs))}:"
        ]
        out += [f"    folio {ln.ref}  {ln.a.fecha}  {ln.a.tipo}  {_m(ln.diferencia)}" for ln in difs]
        if doubt := [ln.ref for ln in ls if ln.a.dudoso]:
            out += [f"  hard to read: {', '.join(doubt)}"]
        out += [
            f"  bookings: {c.con_papel} with paper, {c.sin_papel} without, {c.no_comparables} not comparable"
        ]
        out += [f"    without paper: folio {ln.ref}  {ln.a.fecha}" for ln in c.reservas_sin_papel]
        out += [
            f"  {len(c.papeles_sin_asiento)} signed papers without a line in the book (PRIVATE, not published):"
        ]
        out += [
            f"    {r.fecha or 's/f'}  {r.origen}  {_m((r.importe or 0) / r.cantidad)}"
            for r in c.papeles_sin_asiento
        ]
        net = len(c.papeles_sin_asiento) - c.sin_papel
        out += [f"  net, if the bookings without paper are those papers with another date: {net}"]
        out += [
            f"  {c.papeles_posteriores} papers dated after the last line, {c.papeles_sin_fecha} without a date"
        ]
        out += ["  notes that get published (check: no names, no units):"]
        out += [f"    folio {ln.ref}: {ln.a.nota}" for ln in ls if ln.a.nota]
        out += [""]
    if pend := pending_photos(data):
        out += ["to transcribe:", *(f"  {p}" for p in pend)]
    return "\n".join(out) + "\n"
