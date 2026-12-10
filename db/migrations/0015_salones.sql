-- "Salones" (pipeline/alas3/salones.py): the cash books of the Quincho and the SUM, from
-- data/work/salones.json. Replaced in full by every publish. Bookings are anonymous: no name,
-- unit or photo reference is ever stored here, and the booking papers only as counts.
CREATE TABLE salones (
  id TEXT PRIMARY KEY,                        -- 'quincho' | 'sum'
  orden INTEGER NOT NULL,
  nombre TEXT NOT NULL,
  resumen TEXT,
  saldo REAL NOT NULL,                        -- balance written on the last line of the book
  saldo_fecha TEXT NOT NULL,                  -- latest date in the book, YYYY-MM-DD
  folios_faltantes_json TEXT NOT NULL DEFAULT '[]',
  reservas_con_papel INTEGER NOT NULL DEFAULT 0,
  reservas_sin_papel INTEGER NOT NULL DEFAULT 0,
  reservas_no_comparables INTEGER NOT NULL DEFAULT 0, -- outside the dates the papers cover
  observation_ids_json TEXT NOT NULL DEFAULT '[]',
  verified INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE salon_movimientos (
  id INTEGER PRIMARY KEY,
  salon_id TEXT NOT NULL REFERENCES salones(id),
  orden INTEGER NOT NULL,                     -- order of the book, not of the dates
  folio INTEGER NOT NULL,
  fecha TEXT NOT NULL,                        -- as written, YYYY-MM-DD
  ejercicio TEXT NOT NULL,                    -- first month, 'YYYY-09'
  tipo TEXT NOT NULL CHECK (tipo IN ('saldo_inicial','reserva','limpieza','devolucion','gasto','otro_ingreso')),
  detalle TEXT,                               -- gasto / otro_ingreso only
  ingreso REAL NOT NULL DEFAULT 0,
  egreso REAL NOT NULL DEFAULT 0,
  saldo REAL NOT NULL,                        -- as written (computed when the book leaves it blank)
  diferencia REAL NOT NULL DEFAULT 0,         -- written balance - arithmetic
  cantidad INTEGER NOT NULL DEFAULT 1,        -- bookings in the line
  nota TEXT,
  dudoso INTEGER NOT NULL DEFAULT 0,          -- hard to read
  tras_falta INTEGER NOT NULL DEFAULT 0,      -- first line after missing folios
  CHECK (detalle IS NULL OR tipo IN ('gasto','otro_ingreso'))
);
CREATE INDEX idx_salon_movimientos ON salon_movimientos (salon_id, orden);
