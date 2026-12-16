-- The 1999 reform replaced articles 7-30 of the Reglamento de Copropiedad. Replaced articles stay
-- published (comments and links point at them), marked as such.
ALTER TABLE reglamento_articles ADD COLUMN vigente INTEGER NOT NULL DEFAULT 1;
ALTER TABLE reglamento_articles ADD COLUMN nota TEXT;
