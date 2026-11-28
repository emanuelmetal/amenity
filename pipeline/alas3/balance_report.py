"""The "Balance" page as a self-contained, printable report for the owners (`alas3 balance-pdf`).

Same content as the web page (balance.rows + balance_notes.json + the published observations),
laid out to be read on paper: key figures, a short guide, the account and fund equations, a rubro
overview, the observations it cites, then every section with its rows and the auditor's notes.
Aggregates only: the per-line lists of the web page are left out (their descriptions carry
names), so the file can be forwarded. Written to data/out/ (git-ignored); the PDF is printed with
a local Chrome/Chromium in headless mode.
"""

from __future__ import annotations

import html
import re
import shutil
import subprocess
from datetime import date
from pathlib import Path

from .balance import _m, load_balances, load_notes, norm, rows, version_date
from .config import OUT
from .redact import redact_text

CHROME_CANDIDATES = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "google-chrome",
    "chromium",
    "chromium-browser",
)
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre")  # fmt: skip
ESTADOS = {"abierta": "Abierta", "enviada": "Enviada", "respondida": "Respondida", "resuelta": "Resuelta"}


def _period(p: str) -> str:
    return f"{MESES[int(p[5:]) - 1]} {p[:4]}"


def _date(d: str) -> str:
    y, mth, day = d.split("-")
    return f"{int(day)} {MESES[int(mth) - 1][:3]} {y}"


def _pct(part: float, whole: float) -> str:
    return f"{part / whole * 100:.0f} %".replace(".", ",") if whole else "—"


# "Arq. Allende", "Sr. Graneros": a title plus a surname is a person. The report is meant to be
# forwarded, so it keeps the profession and drops the name (observation titles quote liquidación
# lines verbatim).
_TITLED = re.compile(r"\b(Arq|Ing|Sr|Sra|Dr|Dra|Esc)\.?:?\s+[A-ZÁÉÍÓÚÑ][\wÁÉÍÓÚÑáéíóúñ'´-]*(\s+[A-ZÁÉÍÓÚÑ][\wÁÉÍÓÚÑáéíóúñ'´-]*)?")
_ROLE = {"Arq": "arquitectura", "Ing": "ingeniería", "Sr": "una persona", "Sra": "una persona", "Dr": "un profesional",
         "Dra": "una profesional", "Esc": "escribanía"}  # fmt: skip


def no_names(s: str) -> str:
    return _TITLED.sub(lambda m: _ROLE[m[1]], s)


def _e(s: str | None) -> str:
    return html.escape(no_names(redact_text(s) or ""))


def _para(s: str | None) -> str:
    return "".join(f"<p>{_e(p)}</p>" for p in (s or "").split("\n\n") if p.strip())


def _tags(r) -> list[str]:
    out = []
    side = r.seccion.replace("fondo_", "")
    if not r.origen:
        out.append("no figura en las liquidaciones")
    elif len(r.origen) > 1:
        out.append(f"agrupa {len(r.origen)} conceptos de las liquidaciones")
    elif norm(r.origen[0]["concepto"]) != norm(r.concepto):
        out.append("otro nombre en las liquidaciones")
    if r.seccion != "gasto" and any(o["tipo"] not in (side, "gasto") for o in r.origen):
        out.append(f"en las liquidaciones figura como {'egreso' if side == 'ingreso' else 'ingreso'}")
    diff = round(r.importe - r.liquidaciones, 2)
    if r.origen and abs(diff) > 0.01:
        out.append(f"{'+' if diff > 0 else '−'}{_m(abs(diff))} respecto de las liquidaciones")
    return out


def build_html(desde: str | None = None) -> tuple[str, str]:
    """(html, desde). Raises SystemExit when there is no balance with notes."""
    from .ids import expense_line_ids
    from .observations import load_observations
    from .review import queue
    from .yearclose import _liquidaciones

    notes = load_notes()
    balances = [b for b in load_balances() if b.desde in notes.balances]
    b = next((x for x in balances if x.desde == desde), None) if desde else (balances[-1] if balances else None)
    if b is None:
        raise SystemExit("no balance with notes in balance_notes.json")
    note = notes.balances[b.desde]
    liqs = _liquidaciones()
    rs = rows(b, liqs, {p: expense_line_ids(e) for p, e in liqs.items()})
    settled = {int(ln["id"]): ln for ln in queue()["all_lines"]}

    def backed(r) -> float:
        return sum(settled[i]["importe"] for i in r.line_ids if i in settled and settled[i]["settled"])

    obs = {o.id: o for o in load_observations().observations if o.estado != "descartada"}
    cited = sorted({o for r in rs for o in (note.rows[r.key].observaciones if r.key in note.rows else []) if o in obs})

    gastos = [r for r in rs if r.seccion == "gasto"]
    ing = sum(r.importe for r in rs if r.seccion == "ingreso")
    egr = sum(r.importe for r in rs if r.seccion == "egreso")
    fin = sum(r.importe for r in rs if r.seccion == "fondo_ingreso")
    fout = sum(r.importe for r in rs if r.seccion == "fondo_egreso")
    total_backed = sum(backed(r) for r in gastos)
    fondo = (b.fondo.nombre or "Fondo").capitalize()

    def equation(items: list[tuple[str, str, float]]) -> str:
        trs = "".join(
            f'<tr class="{"total" if s == "=" else ""}"><td>{s} {html.escape(lbl)}</td><td class="num">{_m(v)}</td></tr>'
            for s, lbl, v in items
        )
        return f'<table class="eq">{trs}</table>'

    def section(title: str, intro: str | None, srows: list, total: float, extra: str = "", coverage: bool = True) -> str:
        if not srows:
            return ""
        body = []
        for r in srows:
            rn = note.rows.get(r.key)
            tags = "".join(f'<span class="tag">{html.escape(t)}</span>' for t in _tags(r))
            obs_ids = ", ".join(o for o in (rn.observaciones if rn else []) if o in obs)
            share = backed(r) / r.importe if r.importe else 0
            cov = _pct(backed(r), r.importe) if coverage and r.line_ids else ""
            level = "good" if share >= 0.9 else "low" if share < 0.5 else "mid"
            det = f' <span class="det">· {_e(r.detalle)}</span>' if r.detalle else ""
            body.append(
                f'<tbody class="row"><tr><td class="concepto">{_e(r.concepto)}{det}{tags}</td>'
                f'<td class="num">{_m(r.importe)}</td>' + (f'<td class="num cov {level}">{cov}</td>' if coverage else "") + "</tr>"
                f'<tr class="nota"><td colspan="{3 if coverage else 2}">{_para(rn.nota if rn else "")}'
                + (f'<div class="obs">Observaciones: {obs_ids}</div>' if obs_ids else "")
                + "</td></tr></tbody>"
            )
        head = '<th>Concepto</th><th class="num">Importe</th>' + ('<th class="num">Con comprobante y pago</th>' if coverage else "")
        return (
            f'<section><div class="sec-head"><h2>{html.escape(title)}</h2>'
            f'<div class="sec-total">{_m(total)}{f"<span>{extra}</span>" if extra else ""}</div></div>'
            f'{_para(intro)}<table class="rows"><thead><tr>{head}</tr></thead>{"".join(body)}</table></section>'
        )

    rubro_rows = "".join(
        f"<tr><td>{_e(rb.nombre)}</td><td class='num'>{_m(rb.total)}</td><td class='num'>{_pct(rb.total, b.total_gastos)}</td>"
        f"<td class='num'>{_pct(sum(backed(r) for r in gastos if r.rubro == rb.nombre), rb.total)}</td></tr>"
        for rb in b.rubros
    )
    obs_rows = "".join(
        f"<tr><td class='nowrap'>{o}</td><td>{_e(obs[o].titulo)}</td>"
        f"<td class='num'>{_m(obs[o].importe) if obs[o].importe else '—'}</td><td>{ESTADOS.get(obs[o].estado, obs[o].estado)}</td></tr>"
        for o in cited
    )
    sections = [
        section("Ingresos", note.secciones.get("ingreso"), [r for r in rs if r.seccion == "ingreso"], ing, coverage=False),
        section("Egresos (además de los gastos)", note.secciones.get("egreso"), [r for r in rs if r.seccion == "egreso"], egr,
                coverage=False),  # fmt: skip
        *(
            section(rb.nombre.capitalize(), note.secciones.get(rb.nombre), [r for r in gastos if r.rubro == rb.nombre],
                    rb.total, f"{_pct(rb.total, b.total_gastos)} del gasto")  # fmt: skip
            for rb in b.rubros
        ),
        section(f"{fondo}: ingresos", note.secciones.get("fondo"), [r for r in rs if r.seccion == "fondo_ingreso"], fin,
                coverage=False),  # fmt: skip
        section(f"{fondo}: egresos", None, [r for r in rs if r.seccion == "fondo_egreso"], fout),
    ]
    version = version_date(b)
    cierre = "".join(f"<tr><td>{_e(k)}</td><td class='num'>{_m(v)}</td></tr>" for k, v in b.cierre.items())
    doc = f"""<!doctype html>
<html lang="es-AR"><head><meta charset="utf-8"><title>Balance {b.desde[:4]}/{b.hasta[2:4]} explicado · Torre 3</title>
<style>{CSS}</style></head><body>
<header class="cover">
  <div class="kicker">Consorcio Alas III · Torre 3</div>
  <h1>El balance {b.desde[:4]}/{b.hasta[2:4]}, explicado</h1>
  <div class="sub">Ejercicio {_period(b.desde)} a {_period(b.hasta)} · balance de la administración
  {f"del {_date(version)}" if version else ""} · informe del {_date(date.today().isoformat())}</div>
</header>
<div class="kpis">
  <div><span>Gastos del año</span><b>{_m(b.total_gastos)}</b></div>
  <div><span>Saldo final de la cuenta</span><b>{_m(b.saldo_final)}</b></div>
  <div><span>Saldo final del fondo</span><b>{_m(b.fondo.saldo_final)}</b></div>
  <div><span>Gastos con comprobante y pago</span><b>{_pct(total_backed, b.total_gastos)}</b></div>
</div>
<div class="guide"><h3>Cómo leer este informe</h3><ul>
  <li><b>Balance</b>: el resumen del año que presenta la administración. <b>Liquidación</b>: el detalle mensual de expensas. Comparamos cada renglón del balance con la suma de las doce liquidaciones.</li>
  <li><b>Con comprobante y pago</b>: qué parte del importe tiene factura o recibo y además aparece pagada desde la cuenta bancaria del consorcio. Lo que falta no prueba un error: es algo para preguntar.</li>
  <li><b>Observaciones</b> (por ejemplo 2026-08-10): los puntos que la auditoría de los vecinos le plantea a la administración. Están en la lista de la página 2 y en el portal.</li>
  <li>Todos los importes están en pesos, tal como figuran en el balance.</li>
</ul></div>
<section class="resumen"><h2>En pocas palabras</h2>{_para(note.resumen)}</section>
<div class="eqs">
  <div><h3>Cuenta del consorcio</h3>{equation([("", "Saldo inicial", b.saldo_inicial), ("+", "Ingresos", ing), ("−", "Egresos", egr), ("−", "Gastos", b.total_gastos), ("=", "Saldo final", b.saldo_final)])}</div>
  <div><h3>{html.escape(fondo)}</h3>{equation([("", "Saldo inicial", b.fondo.saldo_inicial), ("+", "Ingresos", fin), ("−", "Egresos", fout), ("=", "Saldo final", b.fondo.saldo_final)])}</div>
  <div><h3>Al cierre</h3><table class="eq">{cierre}</table></div>
</div>
<section class="break"><h2>Los gastos por rubro</h2>
<table class="rows simple rubros"><thead><tr><th>Rubro</th><th class="num">Importe</th><th class="num">Del gasto</th><th class="num">Con comprobante y pago</th></tr></thead>
<tbody>{rubro_rows}<tr class="total"><td>Total</td><td class="num">{_m(b.total_gastos)}</td><td class="num">100 %</td><td class="num">{_pct(total_backed, b.total_gastos)}</td></tr></tbody></table></section>
<section><h2>Observaciones que menciona este informe</h2>
<table class="rows simple obslist"><thead><tr><th>N°</th><th>Observación</th><th class="num">Importe</th><th>Estado</th></tr></thead><tbody>{obs_rows}</tbody></table></section>
<h2 class="part break">Renglón por renglón</h2>
{"".join(sections)}
<footer>Fuente: balance de la administración{f" ({_date(version)})" if version else ""} y liquidaciones mensuales de la Torre 3.
Las notas son observaciones de la auditoría de los vecinos, no conclusiones legales. Por privacidad, este informe no incluye el detalle gasto por gasto; está en el portal.</footer>
</body></html>"""
    return doc, b.desde


CSS = """
@page { size: A4; margin: 16mm 14mm 18mm; @bottom-right { content: "Página " counter(page) " de " counter(pages); font: 8pt -apple-system, "Segoe UI", Roboto, Arial, sans-serif; color: #717680; } }
* { box-sizing: border-box; }
body { font: 9.5pt/1.45 -apple-system, "Segoe UI", Roboto, Arial, sans-serif; color: #171717; margin: 0; }
h1 { font-size: 22pt; margin: 2mm 0 1mm; letter-spacing: -0.01em; }
h2 { font-size: 13pt; margin: 0 0 2mm; }
h3 { font-size: 9pt; text-transform: uppercase; letter-spacing: .04em; color: #717680; margin: 0 0 1.5mm; }
p { margin: 0 0 1.6mm; }
.kicker { color: #286cf0; font-weight: 600; text-transform: uppercase; letter-spacing: .06em; font-size: 8.5pt; }
.sub { color: #717680; }
.cover { border-bottom: 2px solid #286cf0; padding-bottom: 3mm; margin-bottom: 4mm; }
.kpis { display: grid; grid-template-columns: repeat(4, 1fr); gap: 3mm; margin-bottom: 4mm; }
.kpis div { background: #f5f5f5; border-radius: 2mm; padding: 2.5mm 3mm; }
.kpis span { display: block; color: #717680; font-size: 8pt; }
.kpis b { font-size: 12pt; font-variant-numeric: tabular-nums; }
.guide { border: 1px solid #e5e5e5; border-left: 3px solid #286cf0; border-radius: 1.5mm; padding: 2.5mm 4mm; margin-bottom: 4mm; }
.guide ul { margin: 0; padding-left: 4mm; } .guide li { margin-bottom: 1mm; }
.resumen { margin-bottom: 4mm; }
.eqs { display: grid; grid-template-columns: 1fr 1fr 1.3fr; gap: 6mm; }
table { width: 100%; border-collapse: collapse; }
.num { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
.nowrap { white-space: nowrap; }
.eq td { padding: .6mm 0; } .eq tr.total td, tr.total td { border-top: 1px solid #171717; font-weight: 700; }
section { margin-top: 6mm; }
.break { break-before: page; }
.part { font-size: 16pt; margin-top: 0; }
.sec-head { display: flex; justify-content: space-between; align-items: baseline; border-bottom: 2px solid #171717; margin-bottom: 2mm; break-after: avoid; }
.sec-head h2 { margin: 0 0 1mm; }
.sec-total { font-weight: 700; font-variant-numeric: tabular-nums; text-align: right; }
.sec-total span { display: block; font-weight: 400; color: #717680; font-size: 8pt; }
.rows { table-layout: fixed; }
.rows th:nth-child(1) { width: 64%; } .rows th:nth-child(2) { width: 20%; } .rows th:nth-child(3) { width: 16%; }
.rubros th:nth-child(1) { width: 46%; } .rubros th:nth-child(2) { width: 24%; } .rubros th:nth-child(3) { width: 12%; } .rubros th:nth-child(4) { width: 18%; }
.obslist th:nth-child(1) { width: 12%; } .obslist th:nth-child(2) { width: 58%; } .obslist th:nth-child(3) { width: 18%; } .obslist th:nth-child(4) { width: 12%; }
.rows th.num { white-space: normal; }
.rows th { text-align: left; font-size: 7.5pt; text-transform: uppercase; letter-spacing: .04em; color: #717680; border-bottom: 1px solid #e5e5e5; padding: 1mm 1.5mm; }
.rows td { padding: 1.4mm 1.5mm; vertical-align: top; }
.rows tbody.row { break-inside: avoid; }
.rows tbody.row tr:first-child td { border-top: 1px solid #e5e5e5; font-weight: 600; }
.rows .cov { font-weight: 600; } .cov.good { color: #00a85b; } .cov.low { color: #b45309; }
.simple td { border-top: 1px solid #e5e5e5; }
.concepto .det { font-weight: 400; color: #717680; }
.tag { display: inline-block; margin: .8mm 0 0 1.5mm; padding: .2mm 1.6mm; border-radius: 1mm; background: #fff4d6; font-size: 7.5pt; font-weight: 500; }
tr.nota td { color: #404040; padding-top: 0; padding-bottom: 2.4mm; }
.obs { font-size: 8pt; color: #717680; }
footer { margin-top: 8mm; padding-top: 2mm; border-top: 1px solid #e5e5e5; color: #717680; font-size: 8pt; }
"""


def chrome() -> str | None:
    for c in CHROME_CANDIDATES:
        if Path(c).exists() or shutil.which(c):
            return c if Path(c).exists() else shutil.which(c)
    return None


def write(desde: str | None = None) -> Path:
    doc, d = build_html(desde)
    OUT.mkdir(parents=True, exist_ok=True)
    html_path = OUT / f"balance-{d}.html"
    html_path.write_text(doc)
    exe = chrome()
    if exe is None:
        print(f"{html_path} written; no Chrome/Chromium found to print it (open it and print to PDF).")
        return html_path
    pdf_path = OUT / f"balance-{d}.pdf"
    subprocess.run([exe, "--headless", "--disable-gpu", "--no-pdf-header-footer", f"--print-to-pdf={pdf_path}",
                    html_path.resolve().as_uri()], check=True, capture_output=True)  # fmt: skip
    return pdf_path
