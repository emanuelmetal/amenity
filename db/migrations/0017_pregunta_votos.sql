-- "Preguntas de los vecinos": questions left by the neighbours, and votes (web/server/votes.ts).
-- A neighbour's question is a row of `comments` with entity_type = 'question' and no entity_id:
-- same anonymity, daily limit, reports and moderation as any comment.

-- One vote per voter and question. Written by the site, never by the pipeline.
-- voter_key = HMAC of the device id (shared link) or of the access code (unit/admin links), under
-- a label of its own, so a vote cannot be matched to the same person's comments.
CREATE TABLE pregunta_votes (
  target_type TEXT NOT NULL CHECK (target_type IN ('pregunta','recibida')),
  target_id TEXT NOT NULL,                    -- preguntas.id | '<comment id>@<YYYYMMDDHHMMSS>'
  voter_key TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  PRIMARY KEY (target_type, target_id, voter_key)
);

-- The neighbours' questions this entry answers, as '<comment id>@<YYYYMMDDHHMMSS>' (the time tells
-- apart the local and the remote database, which number their comments separately).
ALTER TABLE preguntas ADD COLUMN recibidas_json TEXT NOT NULL DEFAULT '[]';
