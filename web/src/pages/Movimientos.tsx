import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { CircleHelp, Landmark, Receipt } from "lucide-react";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { kindLabel, LinkTag, ReceiptDetail } from "../components/ReceiptDetail";
import { Card, Empty, ErrorBox, KpiTile, Loading, PageHeader, Select, SidePanel, StatusTag } from "../components/ui";
import { api, type BankMovement, type MovementExpense, type MovementsPage } from "../lib/api";
import { formatDate, formatMoney, formatPeriod } from "../lib/format";
import { matches, totales, VER, type Ver } from "../lib/movimientos";
import { ExpensePanel } from "./Gastos";

const TODOS = "todos";
interface Open { onLine: (id: number) => void; onTicket: (id: number) => void }

function Movimiento({ m }: { m: BankMovement }) {
  return (
    <>
      <span className="block font-medium text-gray-900 break-words">
        {m.kind === "gastos" ? "Comisiones e impuestos del banco" : m.descripcion}
      </span>
      {m.cheque_numero && (
        <span className="block text-xs">
          Cheque N° {m.cheque_numero}
          {m.kind === "cheque" ? ", todavía sin debitar" : ""}
          {m.cheque_fecha_pago ? `, pagadero el ${formatDate(m.cheque_fecha_pago)}` : ""}
        </span>
      )}
      <span className="block text-xs">
        {m.banco}
        {m.banco && m.page_id ? " · " : ""}
        {m.page_id && (
          <Link className="text-primary hover:underline" to={`/paginas/${m.page_id}`}>
            {m.kind === "cheque" ? "Ver cheque" : "Ver resumen bancario"}
          </Link>
        )}
      </span>
      {m.items.length > 0 && (
        <details className="mt-1 text-xs">
          <summary className="cursor-pointer text-primary">Ver el detalle</summary>
          <ul className="mt-1 space-y-1 rounded bg-gray-50 p-2">
            {m.items.map((it) => (
              <li key={it.descripcion} className="flex justify-between gap-3">
                <span>{it.descripcion}{it.cantidad > 1 ? ` (×${it.cantidad})` : ""}</span>
                <span className="tabular whitespace-nowrap">{formatMoney(it.importe)}</span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </>
  );
}

function Gasto({ m, g, onLine }: { m: BankMovement; g: MovementExpense } & Pick<Open, "onLine">) {
  return (
    <>
      <div className="flex items-start justify-between gap-3">
        <button className="text-left font-medium text-gray-900 hover:text-primary hover:underline" onClick={() => onLine(g.id)}>{g.concepto}</button>
        <span className="tabular whitespace-nowrap text-gray-900">{formatMoney(g.importe)}</span>
      </div>
      {g.detalle && <span className="block text-xs">{g.detalle}</span>}
      <span className="block text-xs">
        {g.rubro}
        {g.period_id !== m.period_id && ` · Liquidación de ${formatPeriod(g.period_id)}`}
        {g.pagos > 1 && ` · Pagado en ${g.pagos} movimientos`}
      </span>
      <LinkTag status={g.status} score={g.score} />
    </>
  );
}

function Comprobantes({ m, g, onTicket }: { m: BankMovement; g: MovementExpense } & Pick<Open, "onTicket">) {
  return (
    <div className="space-y-2">
      {g.comprobantes.map((t) => (
        <div key={t.id}>
          <div className="flex items-start justify-between gap-3">
            <button className="text-left font-medium text-gray-900 hover:text-primary hover:underline" onClick={() => onTicket(t.id)}>
              {t.proveedor ?? "Proveedor sin identificar"}
            </button>
            <span className="tabular whitespace-nowrap text-gray-900">{formatMoney(t.total)}</span>
          </div>
          <span className="block text-xs">{kindLabel(t.kind, t.letra)}{t.fecha ? ` · ${formatDate(t.fecha)}` : ""}</span>
          <LinkTag status={t.status} score={t.score} />
        </div>
      ))}
      {g.falta_comprobante ? (
        <StatusTag status="sin-comprobante" label="Falta comprobante" />
      ) : !g.comprobantes.length ? (
        <span className="text-xs">{m.kind === "gastos" ? "El resumen es el comprobante" : "—"}</span>
      ) : null}
    </div>
  );
}

function SinGasto({ m, primera }: { m: BankMovement; primera: string | null }) {
  if (primera && m.period_id < primera) return <span className="text-xs">Anterior a la primera liquidación publicada</span>;
  return <StatusTag status="sin-comprobante" label="Sin gasto vinculado" />;
}

function Observaciones({ m }: { m: BankMovement }) {
  return m.observaciones.map((o) => (
    <Link key={o.id} className="mt-1 block text-xs text-primary hover:underline" to={`/observaciones#obs-${o.id}`}>
      Ver observación: {o.titulo}
    </Link>
  ));
}

function Tabla({ rows, primera, onLine, onTicket }: { rows: BankMovement[]; primera: string | null } & Open) {
  const th = "px-2 py-2 text-xs font-semibold uppercase tracking-wider text-gray-500";
  const td = "px-2 py-3 align-top";
  return (
    <div className="hidden overflow-x-auto md:block" tabIndex={0} role="region" aria-labelledby="movimientos-caption">
      <table className="w-full text-sm">
        <caption id="movimientos-caption" className="sr-only">Movimientos del banco con el gasto y el comprobante que los explican</caption>
        <thead className="bg-gray-50">
          <tr>
            <th scope="col" className={`${th} text-left`}>Fecha</th>
            <th scope="col" className={`${th} text-left`}>Movimiento</th>
            <th scope="col" className={`${th} text-right`}>Importe</th>
            <th scope="col" className={`${th} text-left`}>Gasto que paga</th>
            <th scope="col" className={`${th} text-left`}>Comprobante</th>
          </tr>
        </thead>
        {/* One tbody per movement, one row per gasto: each receipt sits beside the gasto it backs. */}
        {rows.map((m) => {
          const span = Math.max(1, m.gastos.length);
          return (
            <tbody key={m.id} className="border-t border-gray-200">
              {(m.gastos.length ? m.gastos : [null]).map((g, i) => (
                <tr key={g?.id ?? "none"}>
                  {i === 0 && (
                    <>
                      <td rowSpan={span} className={`${td} whitespace-nowrap`}>{formatDate(m.fecha)}</td>
                      <td rowSpan={span} className={`${td} w-[25%]`}><Movimiento m={m} /><Observaciones m={m} /></td>
                      <td rowSpan={span} className={`${td} tabular whitespace-nowrap text-right font-semibold text-gray-900`}>{formatMoney(m.importe)}</td>
                    </>
                  )}
                  {g ? (
                    <>
                      <td className={`${td} w-[26%] ${i ? "border-t border-gray-100" : ""}`}><Gasto m={m} g={g} onLine={onLine} /></td>
                      <td className={`${td} w-[22%] ${i ? "border-t border-gray-100" : ""}`}><Comprobantes m={m} g={g} onTicket={onTicket} /></td>
                    </>
                  ) : (
                    <td colSpan={2} className={td}><SinGasto m={m} primera={primera} /></td>
                  )}
                </tr>
              ))}
            </tbody>
          );
        })}
      </table>
    </div>
  );
}

/** Phones: each movement with its gastos and receipts stacked under it. */
function Lista({ rows, primera, onLine, onTicket }: { rows: BankMovement[]; primera: string | null } & Open) {
  return (
    <ul className="divide-y divide-gray-200 text-sm md:hidden">
      {rows.map((m) => (
        <li key={m.id} className="space-y-2 px-4 py-3">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <span className="block text-xs">{formatDate(m.fecha)}</span>
              <Movimiento m={m} />
              <Observaciones m={m} />
            </div>
            <span className="tabular whitespace-nowrap font-semibold text-gray-900">{formatMoney(m.importe)}</span>
          </div>
          {m.gastos.length ? (
            m.gastos.map((g) => (
              <div key={g.id} className="space-y-2 border-l-2 border-gray-200 pl-3">
                <div><span className="block text-xs text-gray-500">Gasto</span><Gasto m={m} g={g} onLine={onLine} /></div>
                <div><span className="block text-xs text-gray-500">Comprobante</span><Comprobantes m={m} g={g} onTicket={onTicket} /></div>
              </div>
            ))
          ) : (
            <SinGasto m={m} primera={primera} />
          )}
        </li>
      ))}
    </ul>
  );
}

export default function Movimientos() {
  const [params, setParams] = useSearchParams();
  const asked = params.get("mes") ?? "";
  const mes = asked === TODOS || /^\d{4}-\d{2}$/.test(asked) ? asked : "";
  const ver: Ver | "" = VER.find((v) => v === params.get("ver")) ?? "";
  const [line, setLine] = useState<number | null>(null);
  const [ticket, setTicket] = useState<number | null>(null);
  const q = useQuery({
    queryKey: ["movements", mes],
    queryFn: () => api<MovementsPage>("/movements", { period: mes }),
    placeholderData: keepPreviousData,
  });
  const set = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  };
  if (q.isLoading) return <Loading />;
  if (q.error) return <ErrorBox error={q.error} />;
  const d = q.data!;
  if (!d.meses.length) {
    return (
      <>
        <PageHeader title="Movimientos" />
        <Empty>Todavía no hay resúmenes bancarios cargados.</Empty>
      </>
    );
  }
  const rows = d.movimientos.filter((m) => matches(m, ver));
  const t = totales(d.movimientos);
  const open = { primera: d.primera_liquidacion, onLine: setLine, onTicket: setTicket };
  return (
    <>
      <PageHeader
        title="Movimientos"
        subtitle="Cada pago que salió de la cuenta del banco, con el gasto y el comprobante que lo explican"
        actions={
          <div className="flex flex-wrap gap-2">
            <Select value={mes || (d.period ?? TODOS)} aria-label="Mes" onChange={(e) => set("mes", e.target.value)}>
              <option value={TODOS}>Todos los meses</option>
              {d.meses.map((p) => <option key={p} value={p}>{formatPeriod(p)}</option>)}
            </Select>
            <Select value={ver} aria-label="Qué mostrar" onChange={(e) => set("ver", e.target.value)}>
              <option value="">Todos los movimientos</option>
              <option value="sin-gasto">Sin gasto vinculado</option>
              <option value="sin-comprobante">Falta comprobante</option>
            </Select>
          </div>
        }
      />
      <p className="text-sm text-gray-600">
        Salen de los resúmenes bancarios que envió la administración. Esta página no muestra los ingresos. Un pago puede cubrir varios
        gastos, y un gasto puede pagarse en varias veces.
      </p>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <KpiTile icon={<Landmark size={18} />} label="Salió del banco" value={formatMoney(t.total)} />
        <KpiTile icon={<Receipt size={18} />} label="Con gasto vinculado" value={formatMoney(t.conGasto)} />
        <KpiTile icon={<CircleHelp size={18} />} label="Sin gasto vinculado" value={formatMoney(t.sinGasto)} />
      </div>
      <Card
        title={d.period ? formatPeriod(d.period) : "Todos los meses"}
        actions={<span className="text-xs text-gray-500">{rows.length} {rows.length === 1 ? "movimiento" : "movimientos"}</span>}
        bodyClassName="p-0 pt-2"
      >
        {rows.length ? (
          <>
            <Lista rows={rows} {...open} />
            <Tabla rows={rows} {...open} />
          </>
        ) : (
          <Empty>No hay movimientos para mostrar.</Empty>
        )}
      </Card>
      <ExpensePanel id={line} onClose={() => setLine(null)} />
      <SidePanel open={ticket !== null} onClose={() => setTicket(null)} title="Comprobante">
        {ticket !== null && <ReceiptDetail id={ticket} />}
      </SidePanel>
    </>
  );
}
