"""Paths and constants. Everything under data/ is personal data and git-ignored."""

from __future__ import annotations

import os
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DATA = Path(os.environ.get("ALAS3_DATA", REPO / "data"))
INBOX = DATA / "inbox"
WORK = DATA / "work"
OUT = DATA / "out"
WEB = REPO / "web"
DB_NAME = "torre3"
BUCKET = "torre3-files"

KINDS = ("liquidaciones", "comprobantes", "reglamento", "actas", "otro")
# inbox folder -> documents.kind
KIND_MAP = {
    "liquidaciones": "liquidacion",
    "comprobantes": "comprobantes",
    "reglamento": "reglamento",
    "actas": "acta",
    "otro": "otro",
}

# Document kinds processed and published in the current phase (PLAN.md §10).
# Anything else is never published.
PHASE_KINDS = ("reglamento", "liquidacion", "comprobantes", "acta")

# The consortium's ejercicio runs September to August (the administrator's yearly balances,
# data/inbox/balances/). NB: the Reglamento de Copropiedad, art. 15, says January–December.
EJERCICIO_START_MONTH = 9

# First month whose bank movements are payment evidence. The August 2025 legajo also carries
# the July 2025 statement: owner decision (2026-11-26), those movements are left out entirely
# (not matched, reviewed or published). The audit starts at the September 2025 liquidación.
PAYMENTS_START = "2025-08"


def ejercicio(period: str) -> str:
    """First month of the ejercicio a "YYYY-MM" month belongs to: 2026-03 -> "2025-09"."""
    y, m = map(int, period.split("-"))
    return f"{y if m >= EJERCICIO_START_MONTH else y - 1}-{EJERCICIO_START_MONTH:02d}"


# The Libro diario shows what each unit paid. Publishing it on the real site waits for the owner to
# confirm that the comisión or the asamblea agrees (PLAN.md §8): only then set this to True.
DIARIO_REMOTE = False

RENDER_DPI = 150
WEBP_QUALITY = 70
# A page with fewer extractable characters than this is treated as a scan.
MIN_TEXT_CHARS = 40
# Page ids are document_id * PAGE_ID_FACTOR + page_no (stable across runs).
PAGE_ID_FACTOR = 10_000
