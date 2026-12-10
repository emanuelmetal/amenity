import type { SalonMovimiento } from "./api";

const CENT = 0.005;
export const hasDiff = (m: SalonMovimiento) => Math.abs(m.diferencia) > CENT;

export interface SalonResumen {
  inicial: number;
  reservas: number;
  cantidad: number; // bookings
  otros: number;
  devoluciones: number;
  limpieza: number;
  compras: number;
  diferencia: number; // what the book's own arithmetic adds or loses
  faltantes: number; // change of the balance on missing pages
  final: number;
}

/** Totals of one ejercicio (or the whole book). Opening + income - expenses + differences + missing pages = closing. */
export function resumen(all: SalonMovimiento[], rows: SalonMovimiento[]): SalonResumen {
  const sum = (tipo: SalonMovimiento["tipo"], k: "ingreso" | "egreso" | "cantidad") =>
    rows.filter((m) => m.tipo === tipo).reduce((s, m) => s + m[k], 0);
  const first = rows[0];
  const prev = first ? all[all.indexOf(first) - 1] : undefined;
  const inicial = prev?.saldo ?? (first?.tipo === "saldo_inicial" ? first.saldo : 0);
  const final = rows.at(-1)?.saldo ?? inicial;
  const r = {
    inicial,
    reservas: sum("reserva", "ingreso"),
    cantidad: sum("reserva", "cantidad"),
    otros: sum("otro_ingreso", "ingreso"),
    devoluciones: sum("devolucion", "egreso"),
    limpieza: sum("limpieza", "egreso"),
    compras: sum("gasto", "egreso"),
    final,
  };
  const cents = (n: number) => (Math.abs(n) > CENT ? Math.round(n * 100) / 100 : 0);
  const diferencia = cents(rows.reduce((s, m) => s + m.diferencia, 0));
  const faltantes = cents(final - (inicial + r.reservas + r.otros - r.devoluciones - r.limpieza - r.compras + diferencia));
  return { ...r, diferencia, faltantes };
}

/**
 * Balance at the end of each month. The book is not always in date order, so a month closes with
 * the last line before the first one of a later month. Months after missing pages start with a null.
 */
export function saldosPorMes(rows: SalonMovimiento[]): { period: string; saldo: number | null }[] {
  const out: { period: string; saldo: number | null }[] = [];
  for (const m of rows) {
    const p = m.fecha.slice(0, 7);
    const last = out.at(-1);
    if (last && p <= last.period) last.saldo = m.saldo;
    else {
      for (let q = last && nextMonth(last.period); q && q < p; q = nextMonth(q))
        out.push({ period: q, saldo: m.tras_falta ? null : out.at(-1)!.saldo });
      out.push({ period: p, saldo: m.saldo });
    }
  }
  return out;
}

function nextMonth(p: string): string {
  const [y, m] = p.split("-").map(Number);
  return m === 12 ? `${y + 1}-01` : `${y}-${String(m + 1).padStart(2, "0")}`;
}
