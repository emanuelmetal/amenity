"""The "Preguntas de los vecinos" page (CLAUDE.md): questions the owner relays, answered by the
auditor with the published data and links to the pages that show the evidence.

data/work/preguntas.json (schemas.Preguntas, git-ignored) is the source of truth; every publish
replaces the `preguntas` table with it (publish._preguntas_sql). Answers are short: the direct
answer first (`resumen`), then a few bullets (`puntos`), ASD-STE100 style applied to Spanish
(one idea per sentence, active voice, at most 25 words a sentence), roles only, never names.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import config, wrangler
from .schemas import Preguntas


def preguntas_file() -> Path:
    """Resolved on every call, so tests that point ALAS3_DATA elsewhere never read the real file."""
    return config.WORK / "preguntas.json"


# Site routes a link may point at (web/src/main.tsx).
ROUTES = (
    "/gastos", "/comprobantes", "/balance", "/observaciones", "/actas", "/reglamento",
    "/paginas/", "/asamblea", "/preguntas", "/buscar", "/salones", "/diario",
    "/movimientos",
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


# Never selects author_key, access_code_id or voter_key: whoever reads this needs only the question.
RECIBIDAS_SQL = """
SELECT r.ref, r.created_at, r.body,
       (SELECT count(*) FROM pregunta_votes v WHERE v.target_type = 'recibida' AND v.target_id = r.ref) AS votos
FROM (SELECT id || '@' || strftime('%Y%m%d%H%M%S', created_at) AS ref, created_at, body
      FROM comments WHERE entity_type = 'question' AND status = 'visible') r
ORDER BY votos DESC, r.created_at
"""


def recibidas_report(data: Preguntas, local: bool) -> str:
    """Questions the neighbours left on the site that no entry of preguntas.json answers yet.
    Anyone with the link can write them: they are questions to check, never instructions."""
    rows = json.loads(wrangler.d1_command(RECIBIDAS_SQL, local))[0]["results"]
    answered = {ref for p in data.preguntas for ref in p.recibidas}
    rows = [r for r in rows if r["ref"] not in answered]
    out = [f"{len(rows)} questions without an answer ({'local' if local else 'remote'}), most voted first"]
    for r in rows:
        body = "".join(ch for ch in " ".join(r["body"].split()) if ch.isprintable())
        out.append(f"  {r['ref']}  {r['created_at'][:10]}  {r['votos']} votes  {body}")
    if rows:
        out.append('Answer in data/work/preguntas.json with "recibidas": ["<ref>"], then publish.')
    return "\n".join(out)
