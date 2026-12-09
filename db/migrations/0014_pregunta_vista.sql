-- A question of "Preguntas de los vecinos" can show a live table under its answer
-- (schemas.PREGUNTA_VISTAS: taxis-encargado, rubro-por-anio, sin-comprobante, movimientos-sin-gasto).
ALTER TABLE preguntas ADD COLUMN vista TEXT;
