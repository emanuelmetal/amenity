"""The "Preguntas de los vecinos" page (CLAUDE.md): questions the owner relays, answered by the
auditor with the published data and links to the pages that show the evidence.

data/work/preguntas.json (schemas.Preguntas, git-ignored) is the source of truth; every publish
replaces the `preguntas` table with it (publish._preguntas_sql). Answers are short: the direct
answer first (`resumen`), then a few bullets (`puntos`), ASD-STE100 style applied to Spanish
(one idea per sentence, active voice, at most 25 words a sentence), roles only, never names.
"""

from __future__ import annotations

import re
from pathlib import Path

from . import config
from .schemas import Preguntas


def preguntas_file() -> Path:
    """Resolved on every call, so tests that point ALAS3_DATA elsewhere never read the real file."""
    return config.WORK / "preguntas.json"


# Site routes a link may point at (web/src/main.tsx).
ROUTES = (
    "/gastos", "/comprobantes", "/balance", "/observaciones", "/actas", "/reglamento",
    "/paginas/", "/asamblea", "/preguntas", "/buscar", "/salones",
)  # fmt: skip
MAX_WORDS = 25  # ASD-STE100 rule 5.1: descriptive sentences, 25 words at most
STE_TARGET = 0.9  # share of sentences within MAX_WORDS


def load_preguntas() -> Preguntas:
    path = preguntas_file()
    if not path.exists():
        return Preguntas()
    data = Preguntas.model_validate_json(path.read_text())  # fails loudly on bad input
    ids = [p.id for p in data.preguntas]
    if len(ids) != len(set(ids)):
        raise ValueError(f"{path}: repeated question ids")
    return data


def sentences(text: str) -> list[str]:
    """Sentences of a text; numbers like "$ 36.000" or "2026-07-02" do not split it."""
    return [s for s in re.split(r"(?<=[.!?])\s+(?=[¿¡A-ZÁÉÍÓÚÑ«(])", text.strip()) if s]


def words(sentence: str) -> int:
    return len(re.findall(r"[\wÁÉÍÓÚÑáéíóúñü$.,%-]+", sentence))


def check(data: Preguntas, obs_ids: set[str]) -> list[str]:
    """Problems that block publishing (bad link, unpublished observation) and STE warnings."""
    problems: list[str] = []
    for p in data.preguntas:
        for link in p.links:
            if not link.to.startswith(ROUTES):
                problems.append(f"{p.id}: link {link.to!r} is not a site route")
            m = re.match(r"^/observaciones#obs-(.+)$", link.to)
            if m and m.group(1) not in obs_ids:
                problems.append(f"{p.id}: link to observation {m.group(1)} that is not published")
        for o in p.observaciones:
            if o not in obs_ids:
                problems.append(f"{p.id}: observation {o} is not published")
    return problems


def ste_report(data: Preguntas) -> list[str]:
    """Sentences over MAX_WORDS, and questions under the STE_TARGET share (warnings only)."""
    out: list[str] = []
    for p in data.preguntas:
        ss = [s for t in [p.resumen, *p.puntos] for s in sentences(t)]
        long = [s for s in ss if words(s) > MAX_WORDS]
        for s in long:
            out.append(f"{p.id}: {words(s)} words: {s[:80]}…")
        if ss and 1 - len(long) / len(ss) < STE_TARGET:
            out.append(f"{p.id}: only {1 - len(long) / len(ss):.0%} of sentences within {MAX_WORDS} words")
    return out
