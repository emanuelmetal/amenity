-- Time printed on a receipt (schemas.Ticket.hora): "HH:MM" or "HH:MM-HH:MM" (a taxímetro's
-- start and end of the trip). Shown in "¿Cuánto se gastó en taxis del encargado?".
ALTER TABLE tickets ADD COLUMN hora TEXT;
