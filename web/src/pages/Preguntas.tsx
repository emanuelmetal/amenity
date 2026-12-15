import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronRight, ThumbsUp } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router";
import { CommentForm, CommentItem, useMe } from "../components/Comments";
import { LedgerNote } from "../components/LedgerNote";
import { Button, Card, Empty, ErrorBox, Loading, PageHeader, StatusTag, useScrollToHash } from "../components/ui";
import { api, send, type Comment, type LedgerEntry } from "../lib/api";
import { formatDate, formatMoney, formatPeriod } from "../lib/format";


interface Pregunta {
  id: string;
  fecha: string;
  pregunta: string;
  resumen: string;
  puntos: string[];
  links: { label: string; to: string }[];
  observaciones: { id: string; titulo: string; estado: string }[];
  /** A live table shown under the answer (VISTAS). */
  vista: Vista | null;
  verified: number;
  votos: number;
  mi_voto: boolean;
}

/** "Me interesa": the viewer's only vote on a question, which they can take back. */
function Voto({ tipo, id, votos, mio }: { tipo: "pregunta" | "recibida"; id: string | number; votos: number; mio: boolean }) {
  const qc = useQueryClient();
  const vote = useMutation({
    mutationFn: () => send("POST", "/preguntas/voto", { tipo, id, voto: !mio }),
    onSettled: () => qc.invalidateQueries({ queryKey: ["preguntas"] }),
  });
  return (
    <Button
      type="button"
      aria-pressed={mio}
      aria-label={`Me interesa esta pregunta (${votos} ${votos === 1 ? "voto" : "votos"})`}
      title={vote.error ? "No se pudo votar. Probá de nuevo." : mio ? "Sacar mi voto" : "Me interesa"}
      disabled={vote.isPending}
      onClick={() => vote.mutate()}
      className={`shrink-0 text-xs ${vote.error ? "border-error" : mio ? "border-primary text-primary" : ""}`}
    >
      <ThumbsUp size={14} aria-hidden className={mio ? "fill-current" : ""} />
      <span className="hidden sm:inline">Me interesa</span>
      <span className="tabular">{votos}</span>
    </Button>
  );
}

/** Questions the neighbours left, most voted first, and the form to add one. */
function Recibidas() {
  const qc = useQueryClient();
  const me = useMe();
  const q = useQuery({ queryKey: ["preguntas", "recibidas"], queryFn: () => api<Comment[]>("/preguntas/recibidas") });
  useScrollToHash(!!q.data);
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["preguntas", "recibidas"] });
    qc.invalidateQueries({ queryKey: ["comments", "recent"] });
    qc.invalidateQueries({ queryKey: ["moderation"] });
  };
  return (
    <section id="recibidas" className="scroll-mt-20">
      <Card title="Sin responder todavía">
        <p className="mb-3 text-sm text-gray-600">
          Dejá tu pregunta y votá las que más te interesan. Las más votadas aparecen primero.
        </p>
        <CommentForm entityType="question" entityId={null} onPosted={refresh} />
        {q.isLoading ? (
          <Loading />
        ) : q.error ? (
          <ErrorBox error={q.error} />
        ) : q.data?.length ? (
          <ul className="mt-3 divide-y divide-gray-100 border-t border-gray-200">
            {q.data.map((c) => (
              <CommentItem key={c.id} c={c} admin={me.data?.kind === "admin"} onChanged={refresh}>
                {c.status === "visible" && <Voto tipo="recibida" id={c.id} votos={c.votos ?? 0} mio={!!c.mi_voto} />}
              </CommentItem>
            ))}
          </ul>
        ) : (
          <p className="mt-3 text-sm text-gray-400">No hay preguntas sin responder.</p>
        )}
      </Card>
    </section>
  );
}

/** One question of the accordion: a native <details> (findable with Ctrl+F while closed,
 *  keyboard and screen-reader ready). The chevron sits right before the label. */
function Item({ id, open, onToggle, title, vote, children }: {
  id: string; open: boolean; onToggle: (open: boolean) => void; title: string; vote: ReactNode; children: ReactNode;
}) {
  return (
    <div className="relative border-b border-gray-200 last:border-b-0">
      <details
        id={id}
        open={open}
        onToggle={(e) => onToggle(e.currentTarget.open)}
        className="pregunta group scroll-mt-4"
      >
        <summary className="flex cursor-pointer list-none items-start gap-2 py-3 pl-4 pr-20 hover:bg-gray-50 sm:pr-40 [&::-webkit-details-marker]:hidden">
          <ChevronRight size={18} aria-hidden className="mt-0.5 shrink-0 text-gray-400 transition-transform group-open:rotate-90 motion-reduce:transition-none" />
          <span className="min-w-0 flex-1 font-medium text-gray-900">{title}</span>
        </summary>
        <div className="pb-5">{children}</div>
      </details>
      {/* Beside the summary, not inside it: voting must not open the answer. */}
      <div className="absolute right-3 top-[5px]">{vote}</div>
    </div>
  );
}

function Respuesta({ p }: { p: Pregunta }) {
  const links = [
    ...p.links.map((l) => ({ key: l.to, to: l.to, label: l.label })),
    ...p.observaciones
      .filter((o) => !p.links.some((l) => l.to === `/observaciones#obs-${o.id}`))
      .map((o) => ({ key: o.id, to: `/observaciones#obs-${o.id}`, label: `Observación: ${o.titulo}` })),
  ];
  return (
    <div className="space-y-3 px-4 pl-10">
      <p className={p.vista ? "text-sm" : "text-lg font-semibold text-gray-900"}>{p.resumen}</p>
      {p.puntos.length > 0 && (
        <ul className="list-disc space-y-1.5 pl-5 text-sm text-gray-700">
          {p.puntos.map((t) => <li key={t}>{t}</li>)}
        </ul>
      )}
      {links.length > 0 && (
        <p className="text-sm">
          <span className="text-gray-500">Para ver el detalle: </span>
          {links.map((l, i) => (
            <span key={l.key}>
              {i > 0 && " · "}
              <Link className="text-primary hover:underline" to={l.to}>{l.label}</Link>
            </span>
          ))}
        </p>
      )}
      {!p.vista && <p className="text-xs text-gray-400">Respondida el {formatDate(p.fecha)}.</p>}
    </div>
  );
}


interface TaxiItem { id: number; fecha: string | null; hora: string | null; period_id: string; proveedor: string | null; descripcion: string | null; total: number; verified: number }
interface RubroYear { anio: string; rubro: string; total: number; meses: number }
interface MissingLine { diario: LedgerEntry[]; id: number; period_id: string; rubro: string; concepto: string; detalle: string | null; importe: number; falta_comprobante: number; falta_pago: number }
interface BankItem { descripcion: string; importe: number; cantidad: number }
interface UnlinkedMovement { id: number; period_id: string; fecha: string; banco: string | null; descripcion: string; importe: number; kind: "debito" | "gastos" | "cheque"; cheque_numero: string | null; cheque_fecha_pago: string | null; page_id: number | null; items: BankItem[] }
interface MovementMonth { id: string; total: number; vinculado: number }

const th = "px-6 py-2 text-left text-xs font-semibold uppercase tracking-wider text-gray-500";
const thR = `${th} text-right`;
const td = "px-6 py-3";
const tdR = "tabular px-6 py-3 text-right text-gray-900";

function Taxis() {
  const q = useQuery({ queryKey: ["analysis", "taxis"], queryFn: () => api<{ items: TaxiItem[] }>("/analyses/taxis-encargado") });
  if (q.isLoading) return <Loading />;
  if (q.error) return <ErrorBox error={q.error} />;
  const items = q.data!.items;
  if (!items.length) return <Empty>No hay comprobantes de taxi cargados.</Empty>;
  const byMonth = new Map<string, { count: number; total: number }>();
  for (const t of items) {
    const m = byMonth.get(t.period_id) ?? { count: 0, total: 0 };
    byMonth.set(t.period_id, { count: m.count + 1, total: m.total + t.total });
  }
  const total = items.reduce((s, t) => s + t.total, 0);
  return (
    <div className="space-y-6">
      <p className="px-6 text-sm">
        <span className="tabular font-semibold text-gray-900">{items.length}</span> viajes por{" "}
        <span className="tabular font-semibold text-gray-900">{formatMoney(total)}</span> en los períodos con comprobantes cargados.
      </p>
      <table className="w-full text-sm">
        <thead className="bg-gray-50"><tr><th className={th}>Período</th><th className={thR}>Viajes</th><th className={thR}>Total</th></tr></thead>
        <tbody className="divide-y divide-gray-200">
          {[...byMonth.entries()].sort().map(([p, v]) => (
            <tr key={p}><td className={td}>{formatPeriod(p)}</td><td className={tdR}>{v.count}</td><td className={tdR}>{formatMoney(v.total)}</td></tr>
          ))}
        </tbody>
      </table>
      <table className="w-full text-sm">
        <thead className="bg-gray-50"><tr><th className={th}>Fecha</th><th className={th}>Hora</th><th className={th}>Motivo</th><th className={thR}>Importe</th></tr></thead>
        <tbody className="divide-y divide-gray-200">
          {items.map((t) => (
            <tr key={t.id}>
              <td className={`${td} whitespace-nowrap`}>{t.fecha ? formatDate(t.fecha) : formatPeriod(t.period_id)}</td>
              {/* "16:09-16:16": the taxímetro's start and end of the trip. */}
              <td className={`${td} tabular whitespace-nowrap`}>{t.hora ? t.hora.replace("-", " a ") : "—"}</td>
              <td className={td}><Link className="text-gray-900 hover:text-primary" to={`/comprobantes?id=${t.id}`}>{t.descripcion ?? t.proveedor ?? "Taxi"}</Link></td>
              <td className={tdR}>{formatMoney(t.total)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function RubroPorAnio() {
  const q = useQuery({ queryKey: ["analysis", "rubro-por-anio"], queryFn: () => api<{ rows: RubroYear[] }>("/analyses/rubro-por-anio") });
  if (q.isLoading) return <Loading />;
  if (q.error) return <ErrorBox error={q.error} />;
  const rows = q.data!.rows;
  const years = [...new Set(rows.map((r) => r.anio))].sort();
  const rubros = [...new Set(rows.map((r) => r.rubro))];
  const get = (rubro: string, anio: string) => rows.find((r) => r.rubro === rubro && r.anio === anio);
  const months = (anio: string) => Math.max(0, ...rows.filter((r) => r.anio === anio).map((r) => r.meses));
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="bg-gray-50">
          <tr>
            <th className={th}>Rubro</th>
            {years.map((y) => <th key={y} className={thR}>{y} <span className="normal-case tracking-normal text-gray-400">({months(y)} {months(y) === 1 ? "mes" : "meses"})</span></th>)}
          </tr>
        </thead>
        <tbody className="divide-y divide-gray-200">
          {rubros.map((r) => (
            <tr key={r}>
              <td className={td}><Link className="text-gray-900 hover:text-primary" to={`/gastos?rubro=${encodeURIComponent(r)}`}>{r}</Link></td>
              {years.map((y) => <td key={y} className={tdR}>{formatMoney(get(r, y)?.total ?? 0)}</td>)}
            </tr>
          ))}
          <tr className="font-semibold">
            <td className={td}>Total</td>
            {years.map((y) => <td key={y} className={tdR}>{formatMoney(rows.filter((r) => r.anio === y).reduce((s, r) => s + r.total, 0))}</td>)}
          </tr>
        </tbody>
      </table>
      <p className="mt-3 px-6 text-xs text-gray-400">Los años con pocos meses cargados no son comparables con un año completo.</p>
    </div>
  );
}

function SinComprobante() {
  const q = useQuery({
    queryKey: ["analysis", "sin-comprobante"],
    queryFn: () => api<{ items: MissingLine[]; periods_with_receipts: string[] }>("/analyses/sin-comprobante"),
  });
  if (q.isLoading) return <Loading />;
  if (q.error) return <ErrorBox error={q.error} />;
  const { items, periods_with_receipts: periods } = q.data!;
  if (!periods.length) return <Empty>Todavía no hay comprobantes cargados para ningún período.</Empty>;
  return (
    <div className="space-y-4">
      <p className="px-6 text-sm">
        Solo se analizan los períodos con comprobantes o resumen bancario cargados: {periods.map(formatPeriod).join(", ")}. Cada gasto
        necesita las dos cosas: el comprobante de lo que se compró y el pago en el resumen bancario (cuando hay resumen de ese mes).
        Sueldos, cargas sociales y comisiones bancarias no suelen tener comprobante en el legajo.
      </p>
      <p className="px-6 text-sm">
        Si falta el pago bancario, mostramos dónde está el gasto en el Libro diario. Esto indica que la administración lo registró. No prueba
        el pago.
      </p>
      {items.length ? (
        <table className="w-full text-sm">
          <thead className="bg-gray-50"><tr><th className={th}>Período</th><th className={th}>Concepto</th><th className={th}>Falta</th><th className={thR}>Importe</th></tr></thead>
          <tbody className="divide-y divide-gray-200">
            {items.map((l) => (
              <tr key={l.id}>
                <td className={`${td} whitespace-nowrap`}>{formatPeriod(l.period_id)}</td>
                <td className={td}>
                  <Link className="font-medium text-gray-900 hover:text-primary" to={`/gastos?period=${l.period_id}&q=${encodeURIComponent(l.concepto)}`}>{l.concepto}</Link>
                  <span className="block text-xs">{l.rubro}{l.detalle ? ` · ${l.detalle}` : ""}</span>
                  {l.falta_pago ? <span className="block text-xs"><LedgerNote entries={l.diario} /></span> : null}
                </td>
                <td className={td}>
                  <span className="flex flex-col items-start gap-1">
                    {l.falta_comprobante ? <StatusTag status="sin-comprobante" label="Comprobante" /> : null}
                    {l.falta_pago ? <StatusTag status="sin-comprobante" label="Pago bancario" /> : null}
                  </span>
                </td>
                <td className={tdR}>{formatMoney(l.importe)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <Empty>Todos los gastos de esos períodos tienen comprobante y pago.</Empty>
      )}
    </div>
  );
}

function MovimientosSinGasto() {
  const q = useQuery({
    queryKey: ["analysis", "movimientos-sin-gasto"],
    queryFn: () => api<{ items: UnlinkedMovement[]; periods: MovementMonth[] }>("/analyses/movimientos-sin-gasto"),
  });
  if (q.isLoading) return <Loading />;
  if (q.error) return <ErrorBox error={q.error} />;
  const { items, periods } = q.data!;
  if (!periods.length) return <Empty>Todavía no hay resúmenes bancarios cargados.</Empty>;
  return (
    <div className="space-y-6">
      <p className="px-6 text-sm">
        Transferencias a otra cuenta del consorcio, pagos que no coinciden con ninguna línea y comisiones e impuestos del banco
        (el impuesto a los débitos y créditos, Ley 25.413, se cobra sobre cada movimiento) se listan acá hasta que se vinculan.{" "}
        <Link className="text-primary hover:underline" to="/movimientos?mes=todos">Ver todos los movimientos con su gasto</Link>
      </p>
      <table className="w-full text-sm">
        <thead className="bg-gray-50">
          <tr><th className={th}>Mes</th><th className={thR}>Débitos</th><th className={thR}>Vinculados a gastos</th><th className={thR}>Sin vincular</th></tr>
        </thead>
        <tbody className="divide-y divide-gray-200">
          {periods.map((p) => (
            <tr key={p.id}>
              <td className={`${td} whitespace-nowrap`}>{formatPeriod(p.id)}</td>
              <td className={tdR}>{formatMoney(p.total)}</td>
              <td className={tdR}>{formatMoney(p.vinculado)}</td>
              <td className={tdR}>{formatMoney(p.total - p.vinculado)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {items.length ? (
        <table className="w-full text-sm">
          <thead className="bg-gray-50"><tr><th className={th}>Fecha</th><th className={th}>Movimiento</th><th className={thR}>Importe</th></tr></thead>
          <tbody className="divide-y divide-gray-200">
            {items.map((m) => (
              <tr key={m.id}>
                <td className={`${td} whitespace-nowrap`}>{formatDate(m.fecha)}</td>
                <td className={td}>
                  <span className="block font-medium text-gray-900">{m.kind === "gastos" ? "Comisiones e impuestos del banco" : m.descripcion}</span>
                  {m.kind === "cheque" && (
                    <span className="block text-xs">Cheque emitido, todavía sin debitar{m.cheque_fecha_pago ? ` (pagadero el ${formatDate(m.cheque_fecha_pago)})` : ""}</span>
                  )}
                  <span className="block text-xs">
                    {m.kind === "gastos" ? `${m.descripcion} · ` : ""}{m.banco ?? ""}
                    {m.page_id ? <> · <Link className="text-primary hover:underline" to={`/paginas/${m.page_id}`}>{m.kind === "cheque" ? "Ver cheque" : "Ver resumen bancario"}</Link></> : null}
                  </span>
                  {m.items.length > 0 && (
                    <ul className="mt-2 space-y-1 rounded bg-gray-50 p-2 text-xs">
                      {m.items.map((it) => (
                        <li key={it.descripcion} className="flex justify-between gap-3">
                          <span>{it.descripcion}{it.cantidad > 1 ? ` (×${it.cantidad})` : ""}</span>
                          <span className="tabular">{formatMoney(it.importe)}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                </td>
                <td className={tdR}>{formatMoney(m.importe)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <Empty>Todos los movimientos bancarios están vinculados a un gasto.</Empty>
      )}
    </div>
  );
}

/** The live tables an answer can show (schemas.PREGUNTA_VISTAS, api.ts ANALYSES). */
const VISTAS = {
  "taxis-encargado": Taxis,
  "rubro-por-anio": RubroPorAnio,
  "sin-comprobante": SinComprobante,
  "movimientos-sin-gasto": MovimientosSinGasto,
} as const;
type Vista = keyof typeof VISTAS;

export default function Preguntas() {
  const [params] = useSearchParams();
  const q = useQuery({ queryKey: ["preguntas"], queryFn: () => api<Pregunta[]>("/preguntas") });
  const preguntas = q.data ?? [];
  // ?p=<id> opens one; old links used ?ver=<vista>, which is now that question's id.
  const linked = params.get("p") ?? params.get("ver");
  const [open, setOpen] = useState<Set<string>>(() => new Set(linked ? [linked] : []));
  const setItem = (id: string, isOpen: boolean) =>
    setOpen((prev) => {
      if (prev.has(id) === isOpen) return prev;
      const next = new Set(prev);
      if (isOpen) next.add(id);
      else next.delete(id);
      return next;
    });
  const allOpen = preguntas.length > 0 && preguntas.every((p) => open.has(p.id));

  // Bring a linked question into view once the list is there.
  const ready = !q.isLoading;
  useEffect(() => {
    if (ready && linked) document.getElementById(`p-${linked}`)?.scrollIntoView({ block: "start" });
  }, [ready, linked]);

  return (
    <>
      <PageHeader
        title="Preguntas de los vecinos"
        subtitle="Preguntas sobre los gastos, respondidas con los datos publicados. Tocá una pregunta para ver la respuesta y los documentos que la respaldan. Más abajo podés dejar la tuya."
        actions={
          <Button type="button" className="shrink-0 whitespace-nowrap" aria-expanded={allOpen} onClick={() => setOpen(allOpen ? new Set() : new Set(preguntas.map((p) => p.id)))}>
            {allOpen ? "Cerrar todas" : "Abrir todas"}
          </Button>
        }
      />
      {q.error && <ErrorBox error={q.error} />}
      <section aria-label="Preguntas" className="rounded-lg border border-gray-200 bg-white">
        {q.isLoading && <Loading />}
        {ready && !q.error && !preguntas.length && <Empty>Todavía no hay preguntas respondidas.</Empty>}
        {preguntas.map((p) => {
          const Tabla = p.vista ? VISTAS[p.vista] : null;
          return (
            <Item key={p.id} id={`p-${p.id}`} open={open.has(p.id)} onToggle={(o) => setItem(p.id, o)} title={p.pregunta}
                  vote={<Voto tipo="pregunta" id={p.id} votos={p.votos} mio={p.mi_voto} />}>
              <Respuesta p={p} />
              {/* Loaded only when opened: each table runs its own query. */}
              {Tabla && open.has(p.id) && <div className="mt-4"><Tabla /></div>}
            </Item>
          );
        })}
      </section>
      <Recibidas />
    </>
  );
}
