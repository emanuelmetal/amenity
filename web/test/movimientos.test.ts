import { describe, expect, it } from "vitest";
import type { BankMovement } from "../src/lib/api";
import { matches, totales } from "../src/lib/movimientos";

const mov = (p: Partial<BankMovement>) => ({ kind: "debito", importe: 100, vinculado: 1, gastos: [], ...p }) as BankMovement;

describe("movimientos", () => {
  it("leaves cheques not cleared yet out of the totals", () => {
    const rows = [mov({}), mov({ importe: 30, vinculado: 0 }), mov({ kind: "cheque", importe: 999 })];
    expect(totales(rows)).toEqual({ total: 130, conGasto: 100, sinGasto: 30 });
  });

  it("filters by what is missing", () => {
    const falta = mov({ gastos: [{ falta_comprobante: 0 }, { falta_comprobante: 1 }] as BankMovement["gastos"] });
    const suelto = mov({ vinculado: 0 });
    expect([falta, suelto].filter((m) => matches(m, "sin-gasto"))).toEqual([suelto]);
    expect([falta, suelto].filter((m) => matches(m, "sin-comprobante"))).toEqual([falta]);
    expect([falta, suelto].filter((m) => matches(m, ""))).toHaveLength(2);
  });
});
