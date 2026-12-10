import { useQuery } from "@tanstack/react-query";
import { CalendarCheck, HandCoins, ShoppingBag, Wallet } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Link, useSearchParams } from "react-router";
import { SaldoChart } from "../components/charts";
import { Button, Card, Empty, ErrorBox, KpiTile, Loading, PageHeader, Select, StatusTag, useScrollToHash } from "../components/ui";
import { api, type Salon, type SalonMovimiento, type SalonTipo } from "../lib/api";
import { formatDate, formatMoney, formatPeriod } from "../lib/format";
import { hasDiff, resumen, saldosPorMes } from "../lib/salones";

const TIPO: Record<SalonTipo, string> = {
  saldo_inicial: "Saldo anterior",
  reserva: "Reserva",
  limpieza: "Limpieza",
  devolucion: "Devolución de depósito",
  gasto: "Gasto",
  otro_ingreso: "Otro ingreso",
};
const PREVIEW = 12;
const ejercicioLabel = (desde: string) => {
  const y = Number(desde.slice(0, 4));
  return `${formatPeriod(desde)} – ${formatPeriod(`${y + 1}-08`)}`;
};

const concepto = (m: SalonMovimiento) => (m.detalle ?? TIPO[m.tipo]) + (m.cantidad > 1 ? ` (${m.cantidad} reservas)` : "");

function Cuenta({ rows }: { rows: { label: string; value: number; sign?: "+" | "−"; total?: boolean }[] }) {
  return (
    <dl className="space-y-1 text-sm">
      {rows.map((r) => (
        <div key={r.label} className={`flex justify-between gap-3 ${r.total ? "border-t border-gray-200 pt-1 font-semibold" : ""}`}>
          <dt className="text-gray-700">{r.sign ? `${r.sign} ` : ""}{r.label}</dt>
          <dd className="tabular whitespace-nowrap text-gray-900">{formatMoney(r.value)}</dd>
        </div>
      ))}
    </dl>
  );
}

/** What the reader must know about a line: our note, an arithmetic slip of the book, missing pages. */
function Avisos({ m }: { m: SalonMovimiento }) {
  const out: ReactNode[] = [];
  if (hasDiff(m))
    out.push(
      <span key="dif" className="text-gray-700">
        El saldo escrito queda {formatMoney(Math.abs(m.diferencia))} {m.diferencia > 0 ? "por encima" : "por debajo"} de lo que da la cuenta.
      </span>,
    );
  if (m.tras_falta) out.push(<span key="falta">Faltan páginas del libro antes de este renglón.</span>);
  if (m.nota) out.push(<span key="nota">{m.nota}</span>);
  if (m.dudoso) out.push(<span key="dudoso">Difícil de leer en el libro.</span>);
  if (!out.length) return null;
  return <span className="mt-0.5 flex flex-col text-xs text-gray-500">{out}</span>;
}

function Movimientos({ rows }: { rows: SalonMovimiento[] }) {
  const [open, setOpen] = useState(false);
  const list = [...rows].reverse();
  const shown = open ? list : list.slice(0, PREVIEW);
  const head = "px-2 py-2 text-xs font-semibold uppercase tracking-wider text-gray-500";
  return (
    <Card title="Movimientos" actions={<span className="text-xs text-gray-500">Del más nuevo al más viejo</span>} bodyClassName="p-0 pt-2">
      <table className="w-full text-sm">
        <thead className="border-b border-gray-200">
          <tr>
            <th className={`${head} pl-4 text-left`}>Fecha</th>
            <th className={`${head} text-left`}>Concepto</th>
            <th className={`${head} hidden text-right sm:table-cell`}>Ingreso</th>
            <th className={`${head} hidden text-right sm:table-cell`}>Egreso</th>
            <th className={`${head} pr-4 text-right sm:hidden`}>Importe y saldo</th>
            <th className={`${head} hidden pr-4 text-right sm:table-cell`}>Saldo</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-gray-100">
          {shown.map((m) => (
            <tr key={m.id} className={`align-top ${hasDiff(m) ? "bg-warning-subtle" : ""}`}>
              <td className="whitespace-nowrap py-2 pl-4 pr-2 text-gray-600">{formatDate(m.fecha)}</td>
              <td className="px-2 py-2 text-gray-900">{concepto(m)}<Avisos m={m} /></td>
              <td className="tabular hidden whitespace-nowrap px-2 py-2 text-right text-gray-900 sm:table-cell">{m.ingreso ? formatMoney(m.ingreso) : ""}</td>
              <td className="tabular hidden whitespace-nowrap px-2 py-2 text-right text-gray-900 sm:table-cell">{m.egreso ? formatMoney(m.egreso) : ""}</td>
              <td className="tabular whitespace-nowrap py-2 pl-2 pr-4 text-right text-gray-900 sm:hidden">
                {m.ingreso ? `+${formatMoney(m.ingreso)}` : m.egreso ? `−${formatMoney(m.egreso)}` : ""}
                <span className="block text-xs text-gray-500">{formatMoney(m.saldo)}</span>
              </td>
              <td className="tabular hidden whitespace-nowrap py-2 pl-2 pr-4 text-right text-gray-600 sm:table-cell">{formatMoney(m.saldo)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {list.length > PREVIEW && (
        <div className="border-t border-gray-100 p-3 text-center">
          <Button onClick={() => setOpen((o) => !o)} aria-expanded={open}>
            {open ? "Mostrar menos" : `Ver los ${list.length} movimientos`}
          </Button>
        </div>
      )}
    </Card>
  );
}

function Seccion({ s, ejercicio }: { s: Salon; ejercicio: string }) {
  const rows = ejercicio ? s.movimientos.filter((m) => m.ejercicio === ejercicio) : s.movimientos;
  const header = (
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 className="text-lg font-semibold text-gray-900">{s.nombre}</h2>
      {!s.verified && <StatusTag status="sin-verificar" />}
    </div>
  );
  if (!rows.length) {
    return <section id={s.id} className="scroll-mt-20 space-y-4">{header}<Card><Empty>Sin movimientos en este ejercicio.</Empty></Card></section>;
  }
  const r = resumen(s.movimientos, rows);
  const compras = rows.filter((m) => m.tipo === "gasto").reverse();
  const difs = rows.filter(hasDiff);
  const cobraDeposito = s.movimientos.some((m) => m.tipo === "devolucion");
  const last = rows.reduce((d, m) => (m.fecha > d ? m.fecha : d), rows[0].fecha);
  return (
    <section id={s.id} className="scroll-mt-20 space-y-4">
      {header}
      {s.resumen && <p className="text-sm text-gray-700">{s.resumen}</p>}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <KpiTile icon={<Wallet size={18} />} label="Saldo según el libro" value={formatMoney(r.final)} footer={<span>Al {formatDate(last)}</span>} />
        <KpiTile icon={<HandCoins size={18} />} label="Ingresos, sin los depósitos devueltos" value={formatMoney(r.reservas + r.otros - r.devoluciones)}
                 footer={<span>{cobraDeposito ? `Depósitos devueltos: ${formatMoney(r.devoluciones)}` : "Esta cuenta no cobra depósito"}</span>} />
        <KpiTile icon={<ShoppingBag size={18} />} label="Gastos" value={formatMoney(r.limpieza + r.compras)}
                 footer={<span>Limpieza: {formatMoney(r.limpieza)}</span>} />
        <KpiTile icon={<CalendarCheck size={18} />} label="Reservas" value={r.cantidad.toLocaleString("es-AR")} footer={<span>Cobradas: {formatMoney(r.reservas)}</span>} />
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Card title="Saldo mes a mes" className="lg:col-span-2">
          <SaldoChart data={saldosPorMes(rows)} label={`Saldo de ${s.nombre} al cierre de cada mes`} />
        </Card>
        <Card title="La cuenta">
          <Cuenta
            rows={[
              { label: "Saldo inicial", value: r.inicial },
              { label: cobraDeposito ? "Reservas, con su depósito" : "Reservas", value: r.reservas, sign: "+" },
              ...(r.otros ? [{ label: "Otros ingresos (clases de yoga)", value: r.otros, sign: "+" as const }] : []),
              ...(r.devoluciones ? [{ label: "Depósitos devueltos", value: r.devoluciones, sign: "−" as const }] : []),
              { label: "Limpieza", value: r.limpieza, sign: "−" },
              { label: "Compras y arreglos", value: r.compras, sign: "−" },
              ...(r.diferencia
                ? [{ label: "Diferencias de suma del libro", value: Math.abs(r.diferencia), sign: r.diferencia > 0 ? ("+" as const) : ("−" as const) }]
                : []),
              ...(r.faltantes
                ? [{ label: "Cambio en las páginas que faltan", value: Math.abs(r.faltantes), sign: r.faltantes > 0 ? ("+" as const) : ("−" as const) }]
                : []),
              { label: "Saldo final", value: r.final, total: true },
            ]}
          />
        </Card>
      </div>

      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-3">
        <Card title="En qué se gastó" className="lg:col-span-2">
          <ul className="divide-y divide-gray-100 text-sm">
            <li className="flex justify-between gap-3 py-2">
              <span className="text-gray-900">
                Limpieza después de cada reserva
                <span className="block text-xs text-gray-500">{rows.filter((m) => m.tipo === "limpieza").length} pagos</span>
              </span>
              <span className="tabular whitespace-nowrap text-gray-900">{formatMoney(r.limpieza)}</span>
            </li>
            {compras.map((m) => (
              <li key={m.id} className="flex justify-between gap-3 py-2">
                <span className="text-gray-900">
                  {m.detalle}
                  <span className="block text-xs text-gray-500">{formatDate(m.fecha)}</span>
                </span>
                <span className="tabular whitespace-nowrap text-gray-900">{formatMoney(m.egreso)}</span>
              </li>
            ))}
          </ul>
        </Card>
        <Card title="Control del libro">
          <ul className="space-y-3 text-sm text-gray-700">
            <li>
              {difs.length
                ? `${difs.length === 1 ? "Un renglón de este período tiene" : `${difs.length} renglones de este período tienen`} un saldo que no coincide con la cuenta. Los movimientos lo marcan con color.`
                : "Todos los saldos de este período coinciden con la cuenta."}
            </li>
            {s.folios_faltantes.length > 0 && <li>Faltan páginas del libro: {s.folios_faltantes.join(", ")}.</li>}
            <li>
              En todo el libro, {s.reservas_con_papel} reservas tienen su formulario o su renglón en la planilla de pagos
              {s.reservas_sin_papel ? `. De ${s.reservas_sin_papel} no encontramos un papel con una fecha cercana` : ""}.
              {s.reservas_no_comparables > 0 && ` Otras ${s.reservas_no_comparables} son de fechas sin formularios para comparar.`}
            </li>
            {s.observaciones.map((o) => (
              <li key={o.id}>
                Observación:{" "}
                <Link to={`/observaciones#obs-${o.id}`} className="font-medium text-primary hover:underline">{o.titulo}</Link>
              </li>
            ))}
          </ul>
        </Card>
      </div>

      <Movimientos key={ejercicio} rows={rows} />
    </section>
  );
}

export default function Salones() {
  const [params, setParams] = useSearchParams();
  const q = useQuery({ queryKey: ["salones"], queryFn: () => api<Salon[]>("/salones") });
  useScrollToHash(!!q.data);
  if (q.isLoading) return <Loading />;
  if (q.error) return <ErrorBox error={q.error} />;
  const salones = q.data ?? [];
  if (!salones.length) {
    return (
      <>
        <PageHeader title="Salones" />
        <Empty>Todavía no hay libros de los salones publicados.</Empty>
      </>
    );
  }
  const ejercicios = [...new Set(salones.flatMap((s) => s.movimientos.map((m) => m.ejercicio)))].sort().reverse();
  const asked = params.get("ejercicio") ?? "";
  const ejercicio = ejercicios.includes(asked) ? asked : "";
  return (
    <>
      <PageHeader
        title="Salones"
        subtitle="La caja del Quincho y la del SUM, separadas de las expensas"
        actions={
          <Select value={ejercicio} aria-label="Ejercicio" onChange={(e) => setParams(e.target.value ? { ejercicio: e.target.value } : {}, { replace: true })}>
            <option value="">Todo el libro</option>
            {ejercicios.map((e) => <option key={e} value={e}>{ejercicioLabel(e)}</option>)}
          </Select>
        }
      />
      <p className="text-sm text-gray-600">
        Copiamos a mano el libro de caja de cada salón, tal como está escrito. Las reservas no muestran nombres ni departamentos.
      </p>
      {salones.map((s) => <Seccion key={s.id} s={s} ejercicio={ejercicio} />)}
    </>
  );
}
