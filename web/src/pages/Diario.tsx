import { useQuery } from "@tanstack/react-query";
import { ArrowDownLeft, ArrowUpRight, CalendarCheck, Wallet } from "lucide-react";
import { Link, useSearchParams } from "react-router";
import { Card, Empty, ErrorBox, KpiTile, Loading, PageHeader, Select } from "../components/ui";
import { api, type Diario as DiarioData, type DiarioMovimiento } from "../lib/api";
import { formatDate, formatMoney, formatPeriod, formatPeriodShort } from "../lib/format";

const TODOS = "todos";
const total = (rows: DiarioMovimiento[]) => rows.reduce((s, m) => s + m.importe, 0);

function Movimientos({ rows, saldo, mes }: { rows: DiarioMovimiento[]; saldo: boolean; mes: boolean }) {
  const head = "px-2 py-2 text-xs font-semibold uppercase tracking-wider text-gray-500";
  const wide = "hidden md:table-cell";
  return (
    <table className="w-full text-sm">
      <caption className="sr-only">Movimientos del libro diario</caption>
      <thead className="border-b border-gray-200">
        <tr>
          <th scope="col" className={`${head} ${wide} pl-4 text-left`}>Fecha</th>
          {mes && <th scope="col" className={`${head} ${wide} text-left`}>Libro de</th>}
          <th scope="col" className={`${head} ${wide} text-left`}>Unidad</th>
          <th scope="col" className={`${head} ${wide} text-left`}>P.H.</th>
          <th scope="col" className={`${head} ${wide} text-left`}>Paga el mes</th>
          <th scope="col" className={`${head} text-left max-md:pl-4`}>Concepto</th>
          <th scope="col" className={`${head} text-right ${saldo ? "max-md:pr-4" : "pr-4"}`}>Importe</th>
          {saldo && <th scope="col" className={`${head} ${wide} pr-4 text-right`}>Saldo</th>}
        </tr>
      </thead>
      <tbody className="divide-y divide-gray-100">
        {rows.map((m) => (
          <tr key={m.id} className="align-top">
            <td className={`${wide} whitespace-nowrap py-2 pl-4 pr-2 text-gray-600`}>{formatDate(m.fecha)}</td>
            {mes && <td className={`${wide} whitespace-nowrap px-2 py-2 text-gray-600`}>{formatPeriodShort(m.period)}</td>}
            <td className={`${wide} whitespace-nowrap px-2 py-2 text-gray-900`}>{m.unidad}</td>
            <td className={`${wide} tabular px-2 py-2 text-gray-600`}>{m.ph}</td>
            <td className={`${wide} whitespace-nowrap px-2 py-2 text-gray-600`}>{m.periodo_pagado && formatPeriodShort(m.periodo_pagado)}</td>
            <td className="px-2 py-2 text-gray-900 [overflow-wrap:anywhere] max-md:pl-4">
              <span className="block text-xs text-gray-500 md:hidden">{formatDate(m.fecha)}</span>
              {m.concepto}
              {m.unidad && (
                <span className="block text-xs text-gray-500 md:hidden">
                  {m.unidad} · P.H. {m.ph}
                  {m.periodo_pagado && ` · paga ${formatPeriodShort(m.periodo_pagado)}`}
                </span>
              )}
            </td>
            <td className={`tabular whitespace-nowrap px-2 py-2 text-right text-gray-900 ${saldo ? "max-md:pr-4" : "pr-4"}`}>
              {m.importe < 0 ? "−" : "+"}{formatMoney(Math.abs(m.importe))}
              {saldo && <span className="block text-xs text-gray-500 md:hidden">{formatMoney(m.saldo)}</span>}
            </td>
            {saldo && <td className={`${wide} tabular whitespace-nowrap py-2 pl-2 pr-4 text-right text-gray-600`}>{formatMoney(m.saldo)}</td>}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export default function Diario() {
  const [params, setParams] = useSearchParams();
  const unidad = params.get("unidad") ?? "";
  const asked = params.get("mes") ?? "";
  const mes = /^\d{4}-\d{2}$/.test(asked) ? asked : "";
  const tipo = unidad ? "" : (params.get("ver") ?? "");
  const qs = new URLSearchParams();
  if (mes) qs.set("period", mes);
  if (unidad) qs.set("unidad", unidad);
  const q = useQuery({ queryKey: ["diario", mes, unidad], queryFn: () => api<DiarioData>(`/diario?${qs}`) });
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
        <PageHeader title="Libro diario" />
        <Empty>Todavía no hay libros publicados.</Empty>
      </>
    );
  }
  const head = d.meses.find((m) => m.period === d.period);
  const entradas = d.movimientos.filter((m) => m.importe > 0);
  const salidas = d.movimientos.filter((m) => m.importe < 0);
  const rows = tipo === "entradas" ? entradas : tipo === "salidas" ? salidas : d.movimientos;
  const u = d.unidades.find((x) => x.unidad === unidad);
  const pagos = new Set(entradas.map((m) => m.fecha)).size;
  return (
    <>
      <PageHeader
        title="Libro diario"
        subtitle="Cada ingreso y cada gasto que registró la administración, en orden"
        actions={
          <div className="flex flex-wrap gap-2">
            <Select value={d.period ?? TODOS} aria-label="Mes" onChange={(e) => set("mes", e.target.value === TODOS ? "" : e.target.value)}>
              {unidad && <option value={TODOS}>Todos los meses</option>}
              {d.meses.map((m) => <option key={m.period} value={m.period}>{formatPeriod(m.period)}</option>)}
            </Select>
            <Select value={unidad} aria-label="Unidad" onChange={(e) => set("unidad", e.target.value)}>
              <option value="">Todas las unidades</option>
              {d.unidades.map((x) => <option key={x.unidad} value={x.unidad}>{x.unidad} · P.H. {x.ph}</option>)}
            </Select>
            {!unidad && (
              <Select value={tipo} aria-label="Entradas o salidas" onChange={(e) => set("ver", e.target.value)}>
                <option value="">Entradas y salidas</option>
                <option value="entradas">Solo entradas</option>
                <option value="salidas">Solo salidas</option>
              </Select>
            )}
          </div>
        }
      />
      <div className="space-y-1 text-sm text-gray-600">
        <p>
          Es el registro de la administración, copiado sin cambios y sin nombres de propietarios. No dice cómo se hizo cada pago: ver{" "}
          <Link to="/preguntas" className="font-medium text-primary hover:underline">¿Cuál es el flujo de efectivo?</Link>
        </p>
        <p>Si falta el pago de un mes, eso no prueba una deuda: puede estar registrado en otro mes.</p>
      </div>
      {unidad ? (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <KpiTile icon={<ArrowDownLeft size={18} />} label={`Pagado por ${unidad}${u ? ` · P.H. ${u.ph}` : ""}`} value={formatMoney(total(entradas))}
                   footer={<span>{d.period ? formatPeriod(d.period) : `${d.meses.length} meses publicados`}</span>} />
          <KpiTile icon={<CalendarCheck size={18} />} label="Días con pagos registrados" value={pagos} />
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <KpiTile icon={<Wallet size={18} />} label="Saldo inicial" value={formatMoney(head?.saldo_inicial)} />
          <KpiTile icon={<ArrowDownLeft size={18} />} label="Entradas" value={formatMoney(total(entradas))} />
          <KpiTile icon={<ArrowUpRight size={18} />} label="Salidas" value={formatMoney(-total(salidas))} />
          <KpiTile icon={<Wallet size={18} />} label="Saldo final" value={formatMoney(head?.saldo_final)} />
        </div>
      )}
      <Card title="Movimientos" actions={<span className="text-xs text-gray-500">{rows.length} renglones</span>} bodyClassName="p-0 pt-2">
        {rows.length ? <Movimientos rows={rows} saldo={!unidad} mes={!d.period} /> : <Empty>No hay movimientos para mostrar.</Empty>}
      </Card>
    </>
  );
}
