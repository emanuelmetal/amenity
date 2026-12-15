import type { BankMovement } from "./api";

export const VER = ["sin-gasto", "sin-comprobante"] as const;
export type Ver = (typeof VER)[number];

/** Same rules as the totals: a "posible coincidencia" is not a gasto yet (`COVERED` in the server). */
export const matches = (m: BankMovement, ver: Ver | "") =>
  ver === "sin-gasto" ? !m.vinculado : ver === "sin-comprobante" ? m.gastos.some((g) => g.falta_comprobante) : true;

/** A cheque that has not cleared yet did not leave the account: it is listed, never added. */
export function totales(rows: BankMovement[]) {
  const debitos = rows.filter((m) => m.kind !== "cheque");
  const sum = (list: BankMovement[]) => list.reduce((s, m) => s + m.importe, 0);
  const total = sum(debitos);
  const conGasto = sum(debitos.filter((m) => m.vinculado));
  return { total, conGasto, sinGasto: total - conGasto };
}
