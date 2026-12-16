-- "Libro diario" (pipeline/alas3/diario.py): the administrator's ledger, month by month. Replaced
-- in full by every publish. Owner decision 2026-12-15: receipts carry the unit and its P.H. number,
-- NEVER a name; nothing here says how or where a receipt was paid (the bank match is totals only and
-- is not stored). Not indexed in search_fts and without comments.
CREATE TABLE diario_meses (
  period TEXT PRIMARY KEY,      -- 'YYYY-MM'
  saldo_inicial REAL NOT NULL,
  saldo_final REAL NOT NULL
);

CREATE TABLE diario_movimientos (
  id INTEGER PRIMARY KEY,
  period TEXT NOT NULL REFERENCES diario_meses(period),
  orden INTEGER NOT NULL,       -- order of the ledger
  fecha TEXT NOT NULL,          -- as printed, may be of another month
  unidad TEXT,                  -- '12/D'; receipts only
  ph INTEGER,
  periodo_pagado TEXT,          -- the month the receipt pays
  codigo TEXT,                  -- the administrator's account code
  concepto TEXT NOT NULL CHECK (instr(concepto, '|') = 0),
  importe REAL NOT NULL,        -- > 0 in, < 0 out
  saldo REAL NOT NULL           -- running balance as printed
);
CREATE INDEX idx_diario_period ON diario_movimientos (period, orden);
CREATE INDEX idx_diario_unidad ON diario_movimientos (unidad, period, orden);
