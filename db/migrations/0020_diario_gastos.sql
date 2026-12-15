-- The Libro diario entries of each gasto (pipeline/alas3/diario.py, match_lines), rebuilt by every
-- publish. Owner decision 2026-12-15: extra information only. The ledger and the liquidación are the
-- same administrator's books, so an entry shows that a gasto was recorded, never that it was paid.
CREATE TABLE diario_gastos (
  expense_line_id INTEGER NOT NULL REFERENCES expense_lines(id) ON DELETE CASCADE,
  diario_id INTEGER NOT NULL REFERENCES diario_movimientos(id) ON DELETE CASCADE,
  PRIMARY KEY (expense_line_id, diario_id)
);
CREATE INDEX idx_diario_gastos_diario ON diario_gastos (diario_id);
