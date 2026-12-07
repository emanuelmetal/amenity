-- "Preguntas de los vecinos" (pipeline/alas3/preguntas.py): questions answered by the auditor
-- with the published data, from data/work/preguntas.json. Replaced in full by every publish.
-- Short public text only: roles, never names, units, CUIT or comments.
CREATE TABLE preguntas (
  id TEXT PRIMARY KEY,                        -- stable slug, /preguntas?p=<id>
  orden INTEGER NOT NULL,
  fecha TEXT NOT NULL,                        -- YYYY-MM-DD, when it was answered
  pregunta TEXT NOT NULL,
  resumen TEXT NOT NULL,                      -- the direct answer
  puntos_json TEXT NOT NULL DEFAULT '[]',     -- short bullets
  links_json TEXT NOT NULL DEFAULT '[]',      -- [{label, to}] site routes only
  observation_ids_json TEXT NOT NULL DEFAULT '[]',
  verified INTEGER NOT NULL DEFAULT 0
);
