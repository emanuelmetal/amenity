-- The administrator's yearly balance, opened up for the "Balance" page (pipeline/alas3/balance.py
-- `rows`): its figures (never the PDF) and the auditor's notes (data/work/balance_notes.json).
-- Replaced in full by every publish. Aggregates only: no units, CUIT or names.
CREATE TABLE balances (
  id TEXT PRIMARY KEY,                  -- first month of the ejercicio, "2025-09"
  desde TEXT NOT NULL,
  hasta TEXT NOT NULL,
  version TEXT,                         -- the balance file's upload date (YYYY-MM-DD)
  saldo_inicial REAL NOT NULL,
  saldo_final REAL NOT NULL,
  total_gastos REAL NOT NULL,
  fondo_nombre TEXT,
  fondo_saldo_inicial REAL,
  fondo_saldo_final REAL,
  cierre_json TEXT NOT NULL DEFAULT '[]',     -- [{concepto, importe}] "Saldo disponible", "Total del activo"...
  rubros_json TEXT NOT NULL DEFAULT '[]',     -- [{rubro, total}] as the balance states them
  resumen TEXT,
  secciones_json TEXT NOT NULL DEFAULT '{}',  -- section -> note
  verified INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE balance_rows (
  id INTEGER PRIMARY KEY,               -- ids.stable_id("balance_row", desde, key)
  balance_id TEXT NOT NULL REFERENCES balances(id) ON DELETE CASCADE,
  seccion TEXT NOT NULL CHECK (seccion IN ('ingreso','egreso','gasto','fondo_ingreso','fondo_egreso')),
  rubro TEXT,
  orden INTEGER NOT NULL,
  concepto TEXT NOT NULL,
  detalle TEXT,
  importe REAL NOT NULL,                -- as the balance states it
  liquidaciones REAL NOT NULL,          -- what the liquidaciones of its months add up to
  origen_json TEXT NOT NULL DEFAULT '[]',   -- [{concepto, importe, tipo}] liquidación conceptos behind it
  meses_json TEXT NOT NULL DEFAULT '[]',    -- [{period, importe}]
  nota TEXT,
  observation_ids_json TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX idx_balance_rows_balance ON balance_rows(balance_id, orden);

CREATE TABLE balance_row_lines (
  row_id INTEGER NOT NULL REFERENCES balance_rows(id) ON DELETE CASCADE,
  expense_line_id INTEGER NOT NULL,
  PRIMARY KEY (row_id, expense_line_id)
);
CREATE INDEX idx_balance_row_lines_line ON balance_row_lines(expense_line_id);
