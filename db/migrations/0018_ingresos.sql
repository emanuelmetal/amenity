-- The month's declared income against the credits of the bank account (pipeline/alas3/ingresos.py),
-- for the Balance page. Replaced in full by every publish. Building totals only: no unit, no name,
-- no single bank credit.
CREATE TABLE ingresos_meses (
  period TEXT PRIMARY KEY,
  declarado REAL,               -- operating account + fund, without recoveries, internal transfers or
                                -- interest; NULL = the liquidación does not close, none of it is used
  banco REAL                    -- credits without the consorcio's own money; NULL = no usable statement
);
