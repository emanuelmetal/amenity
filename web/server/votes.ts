/**
 * Votes on "Preguntas de los vecinos", and the list of questions the neighbours left there.
 *
 * - There are no users: a vote belongs to the device on the shared link, and to the access code on
 *   unit/admin links (one apartment = one vote). auth.ts keeps the device id when the same link
 *   is opened again. Clearing cookies still gives a new vote: the counts are a guide, not a ballot.
 * - voter_key is an HMAC under its own label ("vote-v1"), never returned and never stored next to
 *   an access code id, so votes cannot be matched to the comments of the same person.
 * - A question left by a neighbour is a comment with entity_type 'question' (comments.ts posts,
 *   deletes, reports and moderates it). Once an entry of preguntas.json lists it in `recibidas`,
 *   it leaves the list and its votes count for that entry, once per voter.
 */
import { Hono } from "hono";
import { isAdmin, keyedHash, ownPagesOnly, authorKey, parseId, publicCols, shape, type Bindings, type Row } from "./comments";
import type { Env, SessionData } from "./env";

/** Reference of a neighbour's question (alias `c` of comments), as used in preguntas.json. */
const REF = "c.id || '@' || strftime('%Y%m%d%H%M%S', c.created_at)";
const ANSWERED = `EXISTS (SELECT 1 FROM preguntas p, json_each(p.recibidas_json) j WHERE j.value = ${REF})`;
/** Votes of a published entry (alias `p` of preguntas): its own and those of the questions it answers. */
const VOTES_OF_P = `((v.target_type = 'pregunta' AND v.target_id = p.id)
  OR (v.target_type = 'recibida' AND v.target_id IN (SELECT value FROM json_each(p.recibidas_json))))`;
/** Columns `votos` and `mi_voto` of an entry; ?1 = the viewer's voter key. */
export const PREGUNTA_VOTES = `(SELECT count(DISTINCT v.voter_key) FROM pregunta_votes v WHERE ${VOTES_OF_P}) AS votos,
  EXISTS (SELECT 1 FROM pregunta_votes v WHERE ${VOTES_OF_P} AND v.voter_key = ?1) AS mi_voto`;
const RECIBIDA_VOTES = `(SELECT count(*) FROM pregunta_votes v WHERE v.target_type = 'recibida' AND v.target_id = ${REF}) AS votos,
  EXISTS (SELECT 1 FROM pregunta_votes v WHERE v.target_type = 'recibida' AND v.target_id = ${REF} AND v.voter_key = ?1) AS mi_voto`;

export function voterKey(env: Env, s: SessionData): Promise<string> {
  return keyedHash(env.SESSION_SECRET, "vote-v1", s.kind === "shared" ? `device:${s.deviceId}` : `code:${s.codeId}`);
}

type Votes = { votos: number; mi_voto: number };

export const votes = new Hono<{ Bindings: Bindings }>();
votes.use("*", ownPagesOnly);

/** Questions without an answer yet, most voted first. Admins also see the hidden ones. */
votes.get("/recibidas", async (c) => {
  const admin = isAdmin(c);
  const { results } = await c.env.DB.prepare(
    `SELECT ${publicCols(admin)}, (c.author_key = ?2) AS mine, ${RECIBIDA_VOTES}
     FROM comments c
     WHERE c.entity_type = 'question' AND (c.status = 'visible' OR (?3 = 1 AND c.status = 'hidden')) AND NOT ${ANSWERED}
     ORDER BY votos DESC, c.created_at, c.id LIMIT 500`,
  )
    .bind(await voterKey(c.env, c.env.session), await authorKey(c.env.SESSION_SECRET, c.env.session.deviceId), admin ? 1 : 0)
    .all<Row & Votes>();
  return c.json(shape(results).map((r) => ({ ...r, mi_voto: r.mi_voto === 1 })));
});

/** {tipo: "pregunta" | "recibida", id, voto}: casts or takes back the viewer's only vote. */
votes.post("/voto", async (c) => {
  let input: { tipo?: unknown; id?: unknown; voto?: unknown } | null;
  try {
    input = await c.req.json();
  } catch {
    return c.json({ error: "bad_json" }, 400);
  }
  const { tipo, id, voto } = input ?? {};
  if ((tipo !== "pregunta" && tipo !== "recibida") || typeof voto !== "boolean") return c.json({ error: "bad_request" }, 400);
  const key = await voterKey(c.env, c.env.session);
  const db = c.env.DB;

  if (tipo === "pregunta") {
    if (typeof id !== "string") return c.json({ error: "bad_request" }, 400);
    const found = await db.prepare("SELECT 1 AS ok FROM preguntas WHERE id = ?1").bind(id).first();
    if (!found) return c.json({ error: "not_found" }, 404);
    if (voto) await cast(db, "pregunta", id, key);
    // Taking it back also removes the vote given before the question had an answer.
    else
      await db.prepare(
        `DELETE FROM pregunta_votes AS v WHERE v.voter_key = ?1
           AND EXISTS (SELECT 1 FROM preguntas p WHERE p.id = ?2 AND ${VOTES_OF_P})`,
      ).bind(key, id).run();
    const row = await db.prepare(`SELECT ${PREGUNTA_VOTES} FROM preguntas p WHERE p.id = ?2`).bind(key, id).first<Votes>();
    return c.json({ votos: row?.votos ?? 0, mi_voto: row?.mi_voto === 1 });
  }

  const cid = parseId(String(id ?? ""));
  if (cid === null) return c.json({ error: "bad_request" }, 400);
  const found = await db.prepare(`SELECT ${REF} AS ref FROM comments c WHERE c.id = ?1 AND c.entity_type = 'question' AND c.status = 'visible'`)
    .bind(cid).first<{ ref: string }>();
  if (!found) return c.json({ error: "not_found" }, 404);
  if (voto) await cast(db, "recibida", found.ref, key);
  else
    await db.prepare("DELETE FROM pregunta_votes WHERE target_type = 'recibida' AND target_id = ?1 AND voter_key = ?2")
      .bind(found.ref, key).run();
  const row = await db.prepare(`SELECT ${RECIBIDA_VOTES} FROM comments c WHERE c.id = ?2`).bind(key, cid).first<Votes>();
  return c.json({ votos: row?.votos ?? 0, mi_voto: row?.mi_voto === 1 });
});

/** The primary key makes a second vote a no-op. */
const cast = (db: Env["DB"], type: string, id: string, key: string) =>
  db.prepare("INSERT OR IGNORE INTO pregunta_votes (target_type, target_id, voter_key) VALUES (?1, ?2, ?3)").bind(type, id, key).run();
