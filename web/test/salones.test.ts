import { describe, expect, it } from "vitest";
import type { SalonMovimiento } from "../src/lib/api";
import { resumen, saldosPorMes } from "../src/lib/salones";

const m = (fecha: string, tipo: SalonMovimiento["tipo"], importe: number, saldo: number, extra: Partial<SalonMovimiento> = {}): SalonMovimiento => ({
  id: 0, folio: 1, fecha, ejercicio: "2025-09", tipo, detalle: null, saldo, diferencia: 0, cantidad: 1, nota: null, dudoso: 0, tras_falta: 0,
  ingreso: tipo === "reserva" || tipo === "otro_ingreso" ? importe : 0,
  egreso: tipo === "limpieza" || tipo === "devolucion" || tipo === "gasto" ? importe : 0,
  ...extra,
});

describe("salones", () => {
  it("closes the account of a period, with the book's own slips apart", () => {
    const all = [
      m("2025-08-01", "saldo_inicial", 0, 100),
      m("2025-09-02", "reserva", 45, 145),
      m("2025-09-03", "limpieza", 12, 133),
      m("2025-09-04", "devolucion", 15, 119, { diferencia: 1 }),
      m("2025-09-05", "gasto", 19, 100),
    ];
    expect(resumen(all, all.slice(1))).toEqual({
      inicial: 100, reservas: 45, cantidad: 1, otros: 0, devoluciones: 15, limpieza: 12, compras: 19, diferencia: 1, faltantes: 0, final: 100,
    });
    expect(resumen(all, all)).toMatchObject({ inicial: 100, diferencia: 1 });
    const gap = [m("2025-09-01", "reserva", 10, 10), m("2025-12-01", "reserva", 10, 94, { tras_falta: 1 })];
    expect(resumen(gap, gap)).toMatchObject({ diferencia: 0, faltantes: 74, final: 94 });
  });

  it("takes each month's last balance, fills quiet months and breaks at missing pages", () => {
    expect(saldosPorMes([
      m("2025-10-01", "reserva", 1, 10), m("2025-09-30", "limpieza", 1, 9), // out of order in the book
      m("2025-12-01", "reserva", 1, 20), m("2026-02-01", "reserva", 1, 50, { tras_falta: 1 }),
    ])).toEqual([
      { period: "2025-10", saldo: 9 }, { period: "2025-11", saldo: 9 }, { period: "2025-12", saldo: 20 },
      { period: "2026-01", saldo: null }, { period: "2026-02", saldo: 50 },
    ]);
  });
});
