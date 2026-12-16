"""Privacy redaction (PLAN.md §4.8, §8). SECURITY/PRIVACY CRITICAL.

Three mechanisms, all fail-closed:

1. `redact_text`: masks personal identifiers (person CUIL/CUIT, DNI, CBU/CVU)
   in every string that gets published (page text, expense lines, articles).
2. `page_policy`: decides per page
   - `restricted`: the whole page is never served nor indexed (payroll slips,
     pages that are mostly a debt list, scanned pages without readable text);
   - `hidden_lines`: a block of lines (e.g. "Unidades en mora" at the bottom
     of a liquidación) that is blacked out in the image/PDF and dropped from
     the published text, while the rest of the page stays visible.
3. `sensitive_strings`: exact identifier strings to black out in the PDF and
   the rendered image (see ingest.redacted_pdf).

Company CUITs (prefixes 30, 33, 34) are kept: vendors are public information
and are needed for matching. Person CUIL/CUITs (20, 23, 24, 27) are masked.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

MASK = "[oculto]"

# 22-digit CBU/CVU, optionally separated by spaces/dashes.
_CBU = re.compile(r"(?<!\d)(?:\d[ \-]?){21}\d(?!\d)")
# CUIT/CUIL: 2-8-1 digits with optional separators.
_CUIT = re.compile(r"(?<!\d)(\d{2})[ \-.]?(\d{8}|\d{2}\.\d{3}\.\d{3})[ \-.]?(\d)(?!\d)")
# Labelled CUIL/CUIT, tolerant to spaced separators ("CUIL 20 - 12345678 - 9"). A CUIL label is
# masked whatever the prefix (OCR may misread it); a CUIT label only for person prefixes.
_CUIT_LABELED = re.compile(
    r"(?i)\b(C\.?\s?U\.?\s?I\.?\s?([LT])\.?)(\s*(?:n[°ºo.]*)?\s*:?\s*)(\d{2}\s*[-.]?\s*\d{8}\s*[-.]?\s*\d)(?!\d)"
)
# DNI after a label (dotted, spaced or plain), or in dotted form NN.NNN.NNN.
_DNI_LABELED = re.compile(
    # A CUIT/CUIL label followed by only 7-8 digits is a DNI ("C.U.I.T.: 12345678").
    r"(?i)\b(D\.?\s?N\.?\s?[Il1|]\.?|D\.?\s?U\.?|M\.?\s?I\.?|documento(?:\s+nacional\s+de\s+identidad)?|doc\.|L\.?\s?E\.?|L\.?\s?C\.?"
    r"|C\.?\s?U\.?\s?I\.?\s?[TL]\.?)"
    r"(\s*(?:n[°ºo.]*\s*:?|nro\.?\s*:?|:)?\s*)(\d{1,2}[. ]?\d{3}[. ]?\d{3})\b"
)
# Insurers write a DNI as "D" + zero padding: "D0000012345678".
_DNI_PADDED = re.compile(r"\bD0{2,}(\d{7,8})\b")
_DNI_DOTTED = re.compile(r"(?<![\d.,$])(?<!\$ )\d{1,2}\.\d{3}\.\d{3}(?![\d.,])")
# A taxpayer line: "12345678 - APELLIDO, NOMBRE" (provincial tax slips).
_DNI_NAMED = re.compile(r"(?<![\d.,/-])(\d{7,8})(?=\s+-\s+[A-ZÁÉÍÓÚÑ]{2,}[A-ZÁÉÍÓÚÑ' ]*,\s*[A-ZÁÉÍÓÚÑ]{2,})")
# A long digit run that starts with a person CUIT: the human-readable line under the
# barcode of older AFIP invoices (CUIT + type + point of sale + CAE + due date).
_CUIT_PREFIXED_RUN = re.compile(r"(?<!\d)2[0347]\d{18,}(?!\d)")

PERSON_CUIT_PREFIXES = {"20", "23", "24", "27"}

# Documents about one person (an insurance policy lists the insured, their DNI and home).
PERSONAL_PATTERNS = [
    re.compile(p, re.I)
    for p in (
        r"asegurado\s*/\s*domicilio",
        r"accidentes\s+personales.*\n(?:.*\n){0,40}?.*asegurado",
    )
]

PAYROLL_PATTERNS = [
    re.compile(p, re.I)
    for p in (
        r"recibo\s+de\s+(haberes|sueldo)",
        r"\bF\.?\s?931\b",
        r"liquidaci[oó]n\s+de\s+haberes",
        r"sueldo\s+b[aá]sico",
        r"aportes\s+jubilatorios",
        r"\bSUTERH\b.*\bhaberes\b",
        # Any salary slip, also a vacation month without "sueldo básico".
        r"neto\s+a\s+cobr",
        r"firma\s+(?:del\s+)?empleado",
        r"composici[oó]n\s+salarial",
        r"sueldo\s+neto",
        r"costo\s+total\s+empleador",
    )
]

# Start of a per-unit debt listing (morosos), hidden by default (§8).
_DEBT_START = re.compile(
    r"(?i)unidades\s+(con\s+deudas?|en\s+mora)|\bmoros[oa]s?\b|\bdeudores\b|saldos?\s+deudor"
    r"|(estado|detalle)\s+de\s+(deudas?|cuentas?)\s+por\s+(unidad|u\.?\s?f)"
)
# Lines that clearly end such a block in the administrator's layout.
_DEBT_END = re.compile(r"(?i)^\s*(vencimiento|horario\s+de\s+atenci|la\s+administraci)")
# One unit ("9/A 901", "UF 12", "U.F. 12", "Dpto 4B") followed by an amount. Counted per
# occurrence, not per line: the administrator prints four units per row.
_UNIT_AMOUNT = re.compile(
    r"(?i)(?:\b\d{1,2}\s?/\s?[A-H]\b(?:\s+\d{2,4})?|\bU\.?\s?F\.?\s?\d+|\bdpto\.?\s?\d+\s?[A-H]?\b)"
    r"[^\d\n]{0,40}\$?\s?\d{1,3}(?:[.,]\d{3})*[.,]\d{2}\b"
)
# If this many unit+amount pairs survive outside a hidden block, restrict the whole page.
UNIT_AMOUNTS_RESTRICT = 3


@dataclass
class PagePolicy:
    restricted: str | None = None  # reason, or None
    hidden_lines: set[int] = field(default_factory=set)  # 0-based indexes into the rows passed in
    open_block: bool = False  # a debt block was still open at the end of the page


def valid_cuit(digits: str) -> bool:
    """CUIT/CUIL check digit (mod 11)."""
    if len(digits) != 11 or not digits.isdigit():
        return False
    total = sum(int(d) * w for d, w in zip(digits[:10], (5, 4, 3, 2, 7, 6, 5, 4, 3, 2), strict=True))
    check = 11 - total % 11
    check = {11: 0, 10: 9}.get(check, check)
    return check == int(digits[10])


def _cuit_runs(text: str) -> list[str]:
    # Only when the first 11 digits are a valid CUIT: utility payment barcodes also start with 2x.
    return [m.group(0) for m in _CUIT_PREFIXED_RUN.finditer(text) if valid_cuit(m.group(0)[:11])]


def _mask_cuit(m: re.Match[str]) -> str:
    return MASK if m.group(1) in PERSON_CUIT_PREFIXES else m.group(0)


def _dni_values(text: str) -> set[str]:
    """Numbers the text itself identifies as a person's DNI. The same number is often printed again
    without a label ("Ing. Brutos: 12345678", or under a column header): it is masked there too."""
    return {m.group(3) for m in _DNI_LABELED.finditer(text)} | {
        m.group(1) for m in _DNI_NAMED.finditer(text)
    }


def redact_text(text: str | None) -> str | None:
    if not text:
        return text
    dnis = _dni_values(text)
    text = _CUIT_LABELED.sub(
        lambda m: (
            m.group(0)
            if m.group(2).upper() == "T" and m.group(4)[:2] not in PERSON_CUIT_PREFIXES
            else f"{m.group(1)}{m.group(3)}{MASK}"
        ),
        text,
    )
    text = _CUIT_PREFIXED_RUN.sub(lambda m: MASK if valid_cuit(m.group(0)[:11]) else m.group(0), text)
    text = _CBU.sub(MASK, text)
    text = _CUIT.sub(_mask_cuit, text)
    text = _DNI_LABELED.sub(lambda m: f"{m.group(1)}{m.group(2)}{MASK}", text)
    for dni in dnis:
        text = re.sub(rf"(?<!\d){re.escape(dni)}(?!\d)", MASK, text)
    text = _DNI_PADDED.sub(MASK, text)
    # Dotted 7–8 digit numbers look like DNIs; amounts carry decimals/$ and are excluded by the lookarounds.
    text = _DNI_DOTTED.sub(MASK, text)
    return text


def sensitive_strings(text: str) -> list[str]:
    """The exact substrings `redact_text` would mask (to black out in PDFs/images)."""
    found: list[str] = [
        m.group(4)
        for m in _CUIT_LABELED.finditer(text)
        if m.group(2).upper() == "L" or m.group(4)[:2] in PERSON_CUIT_PREFIXES
    ]
    found += _cuit_runs(text)
    found += [m.group(0) for m in _CBU.finditer(text)]
    found += [m.group(0) for m in _CUIT.finditer(text) if m.group(1) in PERSON_CUIT_PREFIXES]
    found += _dni_values(text)
    found += [m.group(0) for m in _DNI_PADDED.finditer(text)]
    found += [m.group(0) for m in _DNI_DOTTED.finditer(text)]
    return sorted(set(found), key=len, reverse=True)


def page_policy(rows: str | list[str], *, scanned: bool = False, carry_in: bool = False) -> PagePolicy:
    """Decides what of a page may be published.

    `rows` is the raw (unredacted) text of the page, one entry per layout row; a
    string is split on "\n" only (never str.splitlines, whose extra separators would
    shift the indexes). `scanned` pages need at least MIN_TEXT_CHARS of readable text.
    `carry_in` means the previous page ended inside a debt block.
    """
    from .config import MIN_TEXT_CHARS

    lines = rows.split("\n") if isinstance(rows, str) else list(rows)
    text = "\n".join(lines)
    if len(text.strip()) < (MIN_TEXT_CHARS if scanned else 1):
        # Unreadable scan (OCR missing/failed, photo, stamp only) or empty: nobody can check it.
        return PagePolicy(restricted="no_text" if scanned else None)
    if any(p.search(text) for p in PAYROLL_PATTERNS):
        return PagePolicy(restricted="payroll")
    if any(p.search(text) for p in PERSONAL_PATTERNS):
        return PagePolicy(restricted="personal")

    hidden: set[int] = set()
    in_block = carry_in
    for i, line in enumerate(lines):
        if not in_block and _DEBT_START.search(line):
            in_block = True
        elif in_block and _DEBT_END.search(line):
            in_block = False
        if in_block:
            hidden.add(i)

    stray = sum(len(_UNIT_AMOUNT.findall(ln)) for i, ln in enumerate(lines) if i not in hidden)
    if stray >= UNIT_AMOUNTS_RESTRICT:
        return PagePolicy(restricted="debtors", open_block=in_block)
    visible = [ln for i, ln in enumerate(lines) if i not in hidden and ln.strip()]
    if hidden and len(visible) < 3:
        return PagePolicy(restricted="debtors", open_block=in_block)  # essentially the debt list
    return PagePolicy(hidden_lines=hidden, open_block=in_block)


def restriction_reason(text: str) -> str | None:
    """Back-compat helper: whole-page restriction reason, or None."""
    return page_policy(text).restricted
