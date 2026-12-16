import { Link } from "react-router";
import type { LedgerEntry } from "../lib/api";
import { formatDate, formatMoney, formatPeriod } from "../lib/format";

/** Where the Libro diario records a gasto, with the amounts when it was split. */
export function LedgerNote({ entries }: { entries: LedgerEntry[] }) {
  if (!entries.length) return null;
  const { period } = entries[0];
  return (
    <>
      Registrado en el{" "}
      <Link className="text-primary hover:underline" to={`/diario?mes=${period}&ver=salidas`}>Libro diario de {formatPeriod(period)}</Link>
      {entries.length === 1
        ? `, con fecha ${formatDate(entries[0].fecha)}`
        : `, en ${entries.length} partes: ${entries.map((e) => `${formatMoney(e.importe)} (${formatDate(e.fecha)})`).join(" y ")}`}
    </>
  );
}
