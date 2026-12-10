import { useQuery } from "@tanstack/react-query";
import { ChevronDown } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { Card, Empty, ErrorBox, Loading, PageHeader, Select, StatusTag, useScrollToHash } from "../components/ui";
import { api, type BalanceDetail, type BalanceRow, type BalanceSummary, type IngresoMes } from "../lib/api";
import { formatDate, formatMoney, formatMoneyRound, formatPeriod, formatPeriodShort } from "../lib/format";
import { ExpensePanel } from "./Gastos";

const CENT = 0.01;
const plain = (s: string) =>
  s.normalize("NFD").replace(/\p{Mn}/gu, "").toUpperCase().replace(/\s+/g, " ").trim();
const pct = (part: number, whole: number) =>
  whole ? `${(part / whole * 100).toLocaleString("es-AR", { maximumFractionDigits: 1 })} %` : "—";

function Badge({ tone = "gray", children }: { tone?: "gray" | "warning" | "info"; children: ReactNode }) {
  const cls = { gray: "bg-gray-100 text-gray-700", warning: "bg-warning-subtle text-gray-900", info: "bg-info-subtle text-gray-900" }[tone];
  return <span className={`inline-flex items-center rounded-md px-2 py-0.5 text-xs font-medium ${cls}`}>{children}</span>;
}

/** What the row's origin in the liquidaciones says about it, as short tags. */
function rowBadges(r: BalanceRow): ReactNode[] {
  const out: ReactNode[] = [];
  const side = r.seccion.replace("fondo_", "");
  if (!r.origen.length) out.push(<Badge key="none" tone="warning">No figura en las liquidaciones</Badge>);
  else if (r.origen.length > 1) out.push(<Badge key="many" tone="info">Agrupa {r.origen.length} conceptos de las liquidaciones</Badge>);
  else if (plain(r.origen[0].concepto) !== plain(r.concepto)) out.push(<Badge key="name">Otro nombre en las liquidaciones</Badge>);
  if (r.seccion !== "gasto" && r.origen.some((o) => o.tipo !== side && o.tipo !== "gasto"))
    out.push(<Badge key="side">En las liquidaciones figura como {side === "ingreso" ? "egreso" : "ingreso"}</Badge>);
  const diff = r.importe - r.liquidaciones;
  if (r.origen.length && Math.abs(diff) > CENT)
    out.push(<Badge key="diff" tone="warning">{diff > 0 ? "+" : "−"}{formatMoney(Math.abs(diff))} respecto de las liquidaciones</Badge>);
  for (const o of r.observaciones)
    out.push(
      <Link key={o.id} to={`/observaciones?period=${o.id.slice(0, 7)}`} className="inline-flex items-center rounded-md bg-error-subtle px-2 py-0.5 text-xs font-medium text-gray-900 hover:underline">
        Observación {o.id}
      </Link>,
    );
  return out;
}

function Coverage({ r }: { r: BalanceRow }) {
  if (!r.lines.length) return null;
  const share = r.importe ? Math.min(1, r.respaldado / r.importe) : 0;
  const sin = r.lines.filter((l) => !l.respaldado).length;
  return (
    <div className="mt-1.5 space-y-1">
      <div className="h-1.5 w-full rounded-full bg-gray-100" aria-hidden>
        <div className="h-1.5 rounded-full bg-success" style={{ width: `${share * 100}%` }} />
      </div>
      <div className="text-xs text-gray-500">
        {pct(r.respaldado, r.importe)} con comprobante y pago · {r.lines.length} {r.lines.length === 1 ? "gasto" : "gastos"}
        {sin ? `, ${sin} sin respaldo completo` : ""}
      </div>
    </div>
  );
}

function RowItem({ r, onLine }: { r: BalanceRow; onLine: (id: number) => void }) {
  // A link to this row (#fila-<id>, e.g. from Preguntas de los vecinos) opens it.
  const [open, setOpen] = useState(() => window.location.hash === `#fila-${r.id}`);
  const badges = rowBadges(r);
  return (
    <li id={`fila-${r.id}`} className="scroll-mt-4 py-3 first:pt-0 last:pb-0">
      {/* Only the title line toggles: the observation badges below are links, never inside the button. */}
      <button className="flex w-full items-start justify-between gap-3 text-left" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        <span className="min-w-0 flex-1 font-medium text-gray-900">
          {r.concepto}
          {r.detalle && <span className="font-normal text-gray-500"> · {r.detalle}</span>}
        </span>
        <span className="flex shrink-0 items-center gap-2">
          <span className="tabular font-semibold text-gray-900">{formatMoney(r.importe)}</span>
          <ChevronDown size={16} className={`text-gray-400 transition-transform ${open ? "rotate-180" : ""}`} aria-hidden />
        </span>
      </button>
      {badges.length > 0 && <div className="mt-1 flex flex-wrap gap-1.5">{badges}</div>}
      <Coverage r={r} />
      {open && (
        <div className="mt-3 space-y-3 rounded-lg bg-gray-50 p-3 text-sm">
          {r.nota ? <p className="whitespace-pre-line text-gray-800">{r.nota}</p> : <p className="text-gray-500">Sin comentario del auditor.</p>}
          {r.origen.length > 0 && (r.origen.length > 1 || plain(r.origen[0].concepto) !== plain(r.concepto)) && (
            <div>
              <div className="mb-1 text-xs font-semibold uppercase text-gray-500">En las liquidaciones</div>
              <ul className="space-y-0.5">
                {r.origen.map((o) => (
                  <li key={`${o.concepto}-${o.tipo}`} className="flex justify-between gap-3">
                    <span className="text-gray-700">{o.concepto}</span>
                    <span className="tabular text-gray-900">{formatMoney(o.importe)}</span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {r.meses.length > 0 && (
            <div>
              <div className="mb-1 text-xs font-semibold uppercase text-gray-500">Mes por mes (liquidaciones)</div>
              <div className="grid grid-cols-2 gap-x-4 gap-y-0.5 sm:grid-cols-3">
                {r.meses.map((m) => (
                  <div key={m.period} className="flex justify-between gap-2">
                    <span className="text-gray-600">{formatPeriod(m.period)}</span>
                    <span className="tabular text-gray-900">{formatMoney(m.importe)}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
          {r.lines.length > 0 && (
            <div>
              <div className="mb-1 text-xs font-semibold uppercase text-gray-500">Gastos de las liquidaciones</div>
              <ul className="divide-y divide-gray-200 rounded-lg border border-gray-200 bg-white">
                {r.lines.map((l) => (
                  <li key={l.id}>
                    <button className="flex w-full items-center justify-between gap-3 px-3 py-2 text-left hover:bg-gray-50" onClick={() => onLine(l.id)}>
                      <span className="min-w-0">
                        <span className="block truncate text-gray-900">{l.detalle || l.concepto}</span>
                        <span className="flex flex-wrap items-center gap-1.5 text-xs text-gray-500">
                          {formatPeriod(l.period_id)}
                          {l.fondo ? <span>· pagado con el fondo</span> : null}
                          {l.falta_comprobante ? <StatusTag status="sin-comprobante" label="Falta comprobante" /> : null}
                          {l.falta_pago ? <StatusTag status="sin-comprobante" label="Falta pago bancario" /> : null}
                        </span>
                      </span>
                      <span className="tabular shrink-0 text-gray-900">{formatMoney(l.importe)}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </li>
  );
}

function Section({ title, total, extra, note, rows, onLine }: {
  title: string; total: number; extra?: string; note?: string; rows: BalanceRow[]; onLine: (id: number) => void;
}) {
  if (!rows.length) return null;
  return (
    <Card
      title={title}
      actions={
        <span className="text-right">
          <span className="tabular block font-semibold text-gray-900">{formatMoney(total)}</span>
          {extra && <span className="block text-xs text-gray-500">{extra}</span>}
        </span>
      }
    >
      {note && <p className="mb-4 whitespace-pre-line text-sm text-gray-700">{note}</p>}
      <ul className="divide-y divide-gray-100">
        {rows.map((r) => <RowItem key={r.id} r={r} onLine={onLine} />)}
      </ul>
    </Card>
  );
}

function Equation({ items }: { items: { label: string; value: number | null; sign?: "+" | "−" | "=" }[] }) {
  return (
    <dl className="space-y-1 text-sm">
      {items.map((i) => (
        <div key={i.label} className={`flex justify-between gap-3 ${i.sign === "=" ? "border-t border-gray-200 pt-1 font-semibold" : ""}`}>
          <dt className="text-gray-700">{i.sign && i.sign !== "=" ? `${i.sign} ` : ""}{i.label}</dt>
          <dd className="tabular text-gray-900">{formatMoney(i.value)}</dd>
        </div>
      ))}
    </dl>
  );
}

const num = "tabular whitespace-nowrap px-1 py-1.5 text-right sm:px-3";
const headCell = "px-1 py-1.5 text-right align-bottom text-xs font-semibold text-gray-500 first:text-left sm:px-3";
const total = <T,>(rs: T[], f: (r: T) => number) => rs.reduce((s, r) => s + f(r), 0);

function MonthTable({ caption, head, rows, foot }: { caption: string; head: string[]; rows: { mes: string; cells: (number | null)[] }[]; foot: (number | null)[] | null }) {
  return (
    <div className="-mx-1 overflow-x-auto sm:-mx-3">
      <table className="w-full text-xs sm:text-sm">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr>{["Mes", ...head].map((h) => <th key={h} scope="col" className={headCell}>{h}</th>)}</tr>
        </thead>
        <tbody className="divide-y divide-gray-100">
          {rows.map((r) => (
            <tr key={r.mes}>
              <th scope="row" className="whitespace-nowrap px-1 py-1.5 text-left font-normal text-gray-700 sm:px-3">
                <span className="sm:hidden">{formatPeriodShort(r.mes)}</span>
                <span className="hidden sm:inline">{formatPeriod(r.mes)}</span>
              </th>
              {r.cells.map((v, i) => <td key={head[i]} className={`${num} text-gray-900`}>{formatMoneyRound(v)}</td>)}
            </tr>
          ))}
        </tbody>
        {foot && (
          <tfoot>
            <tr className="border-t border-gray-300 font-semibold">
              <th scope="row" className="px-1 py-1.5 text-left sm:px-3">Total</th>
              {foot.map((v, i) => <td key={head[i]} className={num}>{v == null ? "" : formatMoneyRound(v)}</td>)}
            </tr>
          </tfoot>
        )}
      </table>
    </div>
  );
}

const nombres = (ps: IngresoMes[]) => ps.map((m) => formatPeriod(m.period)).join(", ");

/** Declared income of some months against what entered the bank account. */
function IngresosMeses({ meses }: { meses: IngresoMes[] }) {
  const ok = meses.filter((m) => m.banco != null && m.declarado != null);
  const faltan = meses.filter((m) => !ok.includes(m));
  const declarado = total(ok, (m) => m.declarado!);
  const banco = total(ok, (m) => m.banco!);
  const d = declarado - banco;
  return (
    <div className="space-y-2">
      {ok.length > 0 && (
        <p className="text-sm text-gray-700">
          La administración declaró {formatMoneyRound(declarado)}. Al banco entraron {formatMoneyRound(banco)}: {formatMoneyRound(Math.abs(d))}{" "}
          {d >= 0 ? "menos" : "más"} ({pct(Math.abs(d), declarado)}).
        </p>
      )}
      <MonthTable
        caption="Ingresos declarados e ingresos al banco por mes"
        head={["Declarado", "Entró al banco", "No pasó por el banco"]}
        rows={meses.map((m) => ({ mes: m.period, cells: [m.declarado, m.banco, m.banco == null || m.declarado == null ? null : m.declarado - m.banco] }))}
        foot={ok.length ? [declarado, banco, d] : null}
      />
      {faltan.length > 0 && (
        <p className="text-xs text-gray-500">Nos falta un resumen bancario u otro dato para comparar {nombres(faltan)}: fuera del total.</p>
      )}
    </div>
  );
}

/** Text with its observation ids ("2026-08-13") as links. */
function WithObservations({ text }: { text: string }) {
  return text.split(/(\b\d{4}-\d{2}-\d{2}\b)/).map((s, i) =>
    i % 2 ? <Link key={i} to={`/observaciones?period=${s.slice(0, 7)}#obs-${s}`} className="font-medium text-primary hover:underline">{s}</Link> : s,
  );
}

export default function Balance() {
  const { id } = useParams();
  const navigate = useNavigate();
  const [line, setLine] = useState<number | null>(null);
  const list = useQuery({ queryKey: ["balances"], queryFn: () => api<BalanceSummary[]>("/balances") });
  const current = id ?? list.data?.[0]?.id;
  const q = useQuery({ queryKey: ["balance", current], enabled: !!current, queryFn: () => api<BalanceDetail>(`/balances/${current}`) });
  useScrollToHash(!!q.data);

  if (list.isLoading || q.isLoading) return <Loading />;
  if (list.error || q.error) return <ErrorBox error={list.error ?? q.error} />;
  if (!current || !q.data) {
    return (
      <>
        <PageHeader title="Balance del ejercicio" />
        <Empty>Todavía no hay un balance publicado.</Empty>
      </>
    );
  }
  const b = q.data;
  const of = (s: BalanceRow["seccion"]) => b.rows.filter((r) => r.seccion === s);
  const sum = (rs: BalanceRow[]) => rs.reduce((s, r) => s + r.importe, 0);
  const ingresos = of("ingreso");
  const egresos = of("egreso");
  const fondoIn = of("fondo_ingreso");
  const fondoOut = of("fondo_egreso");
  const gastos = of("gasto");
  const rubros = b.rubros.length ? b.rubros : [...new Set(gastos.map((r) => r.rubro ?? ""))].map((rubro) => ({ rubro, total: 0 }));
  const fondo = b.fondo_nombre ? b.fondo_nombre.charAt(0) + b.fondo_nombre.slice(1).toLowerCase() : "Fondo";

  return (
    <>
      <PageHeader
        title="Balance del ejercicio"
        subtitle={`${formatPeriod(b.desde)} a ${formatPeriod(b.hasta)}${b.version ? ` · versión del ${formatDate(b.version)}` : ""}`}
        actions={
          (list.data?.length ?? 0) > 1 ? (
            <Select value={current} onChange={(e) => navigate(`/balance/${e.target.value}`)} aria-label="Ejercicio">
              {list.data!.map((x) => <option key={x.id} value={x.id}>{formatPeriod(x.desde)} – {formatPeriod(x.hasta)}</option>)}
            </Select>
          ) : undefined
        }
      />
      <Card title="Qué dice el balance">
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
          <div className="lg:col-span-2">
            {b.resumen && <p className="whitespace-pre-line text-sm text-gray-800">{b.resumen}</p>}
            <p className="mt-3 text-xs text-gray-500">
              Cifras tomadas del balance de la administración. Cada renglón se abre para ver qué conceptos de las
              liquidaciones lo forman, mes por mes, y cuánto tiene comprobante y pago bancario. Los comentarios son
              observaciones de la auditoría de los vecinos, no conclusiones legales.
            </p>
          </div>
          <div className="space-y-5">
            <div>
              <div className="mb-1 text-xs font-semibold uppercase text-gray-500">Cuenta del consorcio</div>
              <Equation
                items={[
                  { label: "Saldo inicial", value: b.saldo_inicial },
                  { label: "Ingresos", value: sum(ingresos), sign: "+" },
                  { label: "Egresos", value: sum(egresos), sign: "−" },
                  { label: "Gastos", value: b.total_gastos, sign: "−" },
                  { label: "Saldo final", value: b.saldo_final, sign: "=" },
                ]}
              />
            </div>
            {b.fondo_nombre && (
              <div>
                <div className="mb-1 text-xs font-semibold uppercase text-gray-500">{fondo}</div>
                <Equation
                  items={[
                    { label: "Saldo inicial", value: b.fondo_saldo_inicial },
                    { label: "Ingresos", value: sum(fondoIn), sign: "+" },
                    { label: "Egresos", value: sum(fondoOut), sign: "−" },
                    { label: "Saldo final", value: b.fondo_saldo_final, sign: "=" },
                  ]}
                />
              </div>
            )}
            {b.cierre.length > 0 && (
              <div>
                <div className="mb-1 text-xs font-semibold uppercase text-gray-500">Al cierre</div>
                <dl className="space-y-1 text-sm">
                  {b.cierre.map((c) => (
                    <div key={c.concepto} className="flex justify-between gap-3">
                      <dt className="text-gray-700">{c.concepto}</dt>
                      <dd className="tabular text-gray-900">{formatMoney(c.importe)}</dd>
                    </div>
                  ))}
                </dl>
              </div>
            )}
          </div>
        </div>
      </Card>

      {b.ingresos.length > 0 && (
        <Card title="Ingresos declarados y banco">
          {b.secciones.ingresos_mes && (
            <p className="mb-5 whitespace-pre-line text-sm text-gray-800"><WithObservations text={b.secciones.ingresos_mes} /></p>
          )}
          <IngresosMeses meses={b.ingresos} />
          <p className="mt-3 text-xs text-gray-500">
            Declarado: todo lo que las liquidaciones informan como cobrado (expensas, cuotas extra, multas y otros), sin intereses ni
            movimientos internos. Lo que deben las unidades no está incluido.
          </p>
          {b.ingresos_en_curso.length > 0 && (
            <div className="mt-8 border-t border-gray-200 pt-6">
              <h3 className="mb-4 font-semibold text-gray-900">Ejercicio en curso (todavía sin balance)</h3>
              <IngresosMeses meses={b.ingresos_en_curso} />
            </div>
          )}
        </Card>
      )}

      <Section title="Ingresos" total={sum(ingresos)} note={b.secciones.ingreso} rows={ingresos} onLine={setLine} />
      <Section title="Egresos (además de los gastos)" total={sum(egresos)} note={b.secciones.egreso} rows={egresos} onLine={setLine} />
      {rubros.map(({ rubro, total }) => {
        const rs = gastos.filter((r) => (r.rubro ?? "") === rubro);
        const t = total || sum(rs);
        return (
          <Section key={rubro} title={rubro || "Gastos"} total={t} extra={`${pct(t, b.total_gastos)} del gasto`}
                   note={b.secciones[rubro]} rows={rs} onLine={setLine} />
        );
      })}
      <Section title={`${fondo}: ingresos`} total={sum(fondoIn)} note={b.secciones.fondo} rows={fondoIn} onLine={setLine} />
      <Section title={`${fondo}: egresos`} total={sum(fondoOut)} rows={fondoOut} onLine={setLine} />
      <ExpensePanel id={line} onClose={() => setLine(null)} />
    </>
  );
}
