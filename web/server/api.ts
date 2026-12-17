/** Read-only JSON API (Phase 1). Every route runs behind `gate()` in worker.ts. */
import { Hono } from "hono";
import { asamblea } from "./asamblea";
import { comments } from "./comments";
import { BACKED, COVERED, EVIDENCE_PERIODS, LACKS_PAYMENT, LACKS_RECEIPT } from "./coverage";
import type { Env, SessionData } from "./env";
import { PREGUNTA_VOTES, voterKey, votes } from "./votes";

type Bindings = Env & { session: SessionData };

export const api = new Hono<{ Bindings: Bindings }>().basePath("/api");

const PAGE_SIZE = 50;
const MAX_FILTER_VALUES = 100; // bounds the number of SQL parameters per filter
/** Turns free text into a safe FTS5 query: each word quoted, last one as prefix. */
export function toFtsQuery(q: string): string | null {
  const words = q
    .normalize("NFC")
    .split(/[^\p{L}\p{N}]+/u)
    .filter((w) => w.length > 0)
    .slice(0, 8);
  if (words.length === 0) return null;
  return words.map((w, i) => `"${w}"${i === words.length - 1 ? "*" : ""}`).join(" ");
}

function intParam(v: string | undefined): number | null {
  if (v === undefined || v === "") return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

api.get("/me", (c) => c.json({ kind: c.env.session.kind }));

api.get("/periods", async (c) => {
  const { results } = await c.env.DB.prepare(
    `SELECT p.id, p.total, p.document_id,
            (SELECT COALESCE(SUM(importe),0) FROM expense_lines e WHERE e.period_id = p.id AND e.fondo = 0) AS lines_total,
            (SELECT COUNT(*) FROM expense_lines e WHERE e.period_id = p.id) AS lines
     FROM periods p ORDER BY p.id DESC`,
  ).all();
  return c.json(results);
});

api.get("/rubros", async (c) => {
  const { results } = await c.env.DB.prepare(
    "SELECT rubro, COUNT(*) AS lines, SUM(importe) AS total FROM expense_lines GROUP BY rubro ORDER BY rubro",
  ).all();
  return c.json(results);
});

const SORTS: Record<string, string> = {
  period: "e.period_id",
  rubro: "e.rubro",
  concepto: "e.concepto",
  proveedor: "e.proveedor",
  categoria: "e.subcategoria",
  importe: "e.importe",
};

api.get("/expenses", async (c) => {
  const q = c.req.query();
  const where: string[] = [];
  const args: unknown[] = [];
  const add = (sql: string, v: unknown) => {
    args.push(v);
    where.push(sql.replace("?", `?${args.length}`));
  };
  // Multi-value filters: ?period=2026-01&period=2026-02 (repeated, never comma-split: rubros may contain commas).
  const addIn = (col: string, values: string[] | undefined) => {
    const vs = [...new Set((values ?? []).filter(Boolean))].slice(0, MAX_FILTER_VALUES);
    if (!vs.length) return;
    const ph = vs.map((v) => {
      args.push(v);
      return `?${args.length}`;
    });
    where.push(`${col} IN (${ph.join(",")})`);
  };
  addIn("e.period_id", c.req.queries("period"));
  addIn("e.rubro", c.req.queries("rubro"));
  // ?id=…&id=… : exactly the lines an answer in Preguntas de los vecinos points at.
  addIn("e.id", c.req.queries("id")?.filter((v) => /^\d{1,17}$/.test(v)));
  if (q.sin_comprobante === "1") {
    // Only meaningful for periods whose receipts were uploaded; the client says so.
    where.push(`NOT ${BACKED("e")}`);
  }
  const min = intParam(q.min);
  const max = intParam(q.max);
  if (min !== null) add("e.importe >= ?", min);
  if (max !== null) add("e.importe <= ?", max);
  if (q.q) {
    const like = `%${q.q.replace(/[\\%_]/g, (m) => `\\${m}`)}%`;
    args.push(like);
    const n = args.length;
    where.push(
      `(e.concepto LIKE ?${n} ESCAPE '\\' OR e.detalle LIKE ?${n} ESCAPE '\\' OR e.proveedor LIKE ?${n} ESCAPE '\\' OR e.subcategoria LIKE ?${n} ESCAPE '\\')`,
    );
  }
  const whereSql = where.length ? `WHERE ${where.join(" AND ")}` : "";
  const sortCol = SORTS[q.sort ?? ""] ?? "e.period_id";
  const dir = q.dir === "asc" ? "ASC" : "DESC";
  const page = Math.min(10_000, Math.max(1, Math.floor(intParam(q.page) ?? 1)));
  const offset = (page - 1) * PAGE_SIZE;

  const [rows, agg] = await c.env.DB.batch([
    c.env.DB.prepare(
      `SELECT e.id, e.period_id, e.rubro, e.subcategoria, e.concepto, e.detalle, e.proveedor, e.importe, e.fondo,
              CASE WHEN pg.restricted = 0 THEN e.page_id END AS page_id, e.confidence, e.verified,
              (SELECT COUNT(*) FROM expense_ticket_links l WHERE l.expense_line_id = e.id AND l.status != 'rejected') AS tickets,
              (SELECT COUNT(*) FROM expense_payment_links l WHERE l.expense_line_id = e.id AND l.status != 'rejected') AS pagos,
              ${LACKS_RECEIPT("e")} AS falta_comprobante, ${LACKS_PAYMENT("e")} AS falta_pago
       FROM expense_lines e LEFT JOIN pages pg ON pg.id = e.page_id ${whereSql}
       ORDER BY ${sortCol} ${dir}, e.id ASC
       LIMIT ${PAGE_SIZE} OFFSET ${offset}`,
    ).bind(...args),
    c.env.DB.prepare(
      `SELECT COUNT(*) AS count, COALESCE(SUM(CASE WHEN e.fondo = 0 THEN e.importe END),0) AS total,
              COALESCE(SUM(CASE WHEN e.fondo = 1 THEN e.importe END),0) AS fondo_total
       FROM expense_lines e ${whereSql}`,
    ).bind(...args),
  ]);
  const a = (agg.results[0] ?? { count: 0, total: 0, fondo_total: 0 }) as { count: number; total: number; fondo_total: number };
  // Fund outflows apart: `total` matches the liquidaciones' "Total de Gastos".
  return c.json({ rows: rows.results, count: a.count, total: a.total, fondo_total: a.fondo_total, page, pageSize: PAGE_SIZE });
});

/** Libro diario entries of a gasto. Date and amount only (no text, unit or P.H. number). They show
 *  that the administrator recorded it, not that it was paid: never part of coverage.ts. */
const LEDGER = `SELECT x.expense_line_id, m.period, m.fecha, -m.importe AS importe
  FROM diario_gastos x JOIN diario_movimientos m ON m.id = x.diario_id`;
type LedgerRow = { expense_line_id: number; period: string; fecha: string; importe: number };
const ledgerEntry = ({ period, fecha, importe }: LedgerRow) => ({ period, fecha, importe });

api.get("/expenses/:id", async (c) => {
  const row = await c.env.DB.prepare(
    `SELECT e.id, e.period_id, e.rubro, e.subcategoria, e.concepto, e.detalle, e.proveedor, e.importe, e.fondo,
            e.confidence, e.verified, pg.id AS page_id, d.id AS document_id, pg.page_no
     FROM expense_lines e
     LEFT JOIN pages pg ON pg.id = e.page_id AND pg.restricted = 0
     LEFT JOIN documents d ON d.id = pg.document_id
     WHERE e.id = ?1`,
  )
    .bind(c.req.param("id"))
    .first();
  if (!row) return c.json({ error: "not_found" }, 404);
  const { results: tickets } = await c.env.DB.prepare(
    `SELECT t.id, t.kind, t.letra, t.fecha, t.proveedor, t.descripcion, t.total, t.verified, t.source,
            l.score, l.status, ${PUBLIC_PAGE("t.page_id")} AS page_id
     FROM expense_ticket_links l JOIN tickets t ON t.id = l.ticket_id
     WHERE l.expense_line_id = ?1 AND l.status != 'rejected'
     ORDER BY t.total DESC`,
  )
    .bind(c.req.param("id"))
    .all();
  const { results: payRows } = await c.env.DB.prepare(
    `SELECT b.id, b.fecha, b.banco, b.descripcion, b.importe, b.kind, b.items_json, b.cheque_numero, b.cheque_fecha_pago,
            l.score, l.status, ${PUBLIC_PAGE("b.page_id")} AS page_id, b.page_ids_json
     FROM expense_payment_links l JOIN bank_movements b ON b.id = l.movement_id
     WHERE l.expense_line_id = ?1 AND l.status != 'rejected'
     ORDER BY b.importe DESC`,
  )
    .bind(c.req.param("id"))
    .all();
  const payments = await Promise.all(
    (payRows as { items_json: string; page_ids_json: string }[]).map(async ({ items_json, page_ids_json, ...p }) => ({
      ...p,
      items: JSON.parse(items_json) as unknown[],
      pages: await publicPages(c.env, page_ids_json),
    })),
  );
  const { results: actas } = await c.env.DB.prepare(
    `SELECT a.id AS acta_id, a.numero, a.fecha, i.id, i.tipo, i.texto, i.importe
     FROM acta_expense_links x JOIN acta_items i ON i.id = x.acta_item_id JOIN actas a ON a.id = i.acta_id
     WHERE x.expense_line_id = ?1 ORDER BY a.fecha, i.orden`,
  )
    .bind(c.req.param("id"))
    .all();
  const { results: diario } = await c.env.DB.prepare(`${LEDGER} WHERE x.expense_line_id = ?1 ORDER BY m.fecha, m.orden`)
    .bind(c.req.param("id"))
    .all<LedgerRow>();
  return c.json({ ...row, tickets, payments, actas, diario: diario.map(ledgerEntry) });
});

// ---- Receipts (comprobantes) -------------------------------------------------

/** SQL expression: the page id when that page is published, else NULL. */
const PUBLIC_PAGE = (col: string) => `(SELECT p.id FROM pages p WHERE p.id = ${col} AND p.restricted = 0)`;

/** Published page ids from a page_ids_json column (restricted ones are dropped). */
async function publicPages(env: Env, json: string): Promise<{ id: number; document_id: number; page_no: number }[]> {
  const ids = (JSON.parse(json) as unknown[]).filter((x): x is number => Number.isInteger(x)).slice(0, 50);
  if (!ids.length) return [];
  const ph = ids.map((_, i) => `?${i + 1}`).join(",");
  const { results } = await env.DB.prepare(
    `SELECT id, document_id, page_no FROM pages WHERE restricted = 0 AND id IN (${ph}) ORDER BY page_no`,
  )
    .bind(...ids)
    .all<{ id: number; document_id: number; page_no: number }>();
  return results;
}

const TICKET_KINDS = new Set(["factura", "recibo", "presupuesto", "ticket", "servicio", "nota_credito", "nota_debito", "otro"]);

api.get("/tickets", async (c) => {
  const q = c.req.query();
  const where: string[] = [];
  const args: unknown[] = [];
  const add = (sql: string, v: unknown) => {
    args.push(v);
    where.push(sql.replaceAll("?", `?${args.length}`));
  };
  const periods = [...new Set(c.req.queries("period") ?? [])].filter(Boolean).slice(0, MAX_FILTER_VALUES);
  if (periods.length) {
    const ph = periods.map((p) => {
      args.push(p);
      return `?${args.length}`;
    });
    where.push(`t.period_id IN (${ph.join(",")})`);
  }
  if (q.kind && TICKET_KINDS.has(q.kind)) add("t.kind = ?", q.kind);
  if (q.q) add("(t.proveedor LIKE ? ESCAPE '\\' OR t.descripcion LIKE ? ESCAPE '\\')", `%${q.q.replace(/[\\%_]/g, (m) => `\\${m}`)}%`);
  const LINKED = "EXISTS (SELECT 1 FROM expense_ticket_links l WHERE l.ticket_id = t.id AND l.status != 'rejected')";
  if (q.linked === "1") where.push(LINKED);
  if (q.linked === "0") where.push(`NOT ${LINKED}`);
  const whereSql = where.length ? `WHERE ${where.join(" AND ")}` : "";
  const page = Math.min(10_000, Math.max(1, Math.floor(intParam(q.page) ?? 1)));
  const [rows, agg] = await c.env.DB.batch([
    c.env.DB.prepare(
      `SELECT t.id, t.kind, t.letra, t.fecha, t.proveedor, t.descripcion, t.total, t.period_id, t.subcategoria,
              t.verified, t.source, ${PUBLIC_PAGE("t.page_id")} AS page_id, ${LINKED} AS linked
       FROM tickets t ${whereSql}
       ORDER BY t.period_id DESC, t.fecha DESC, t.id
       LIMIT ${PAGE_SIZE} OFFSET ${(page - 1) * PAGE_SIZE}`,
    ).bind(...args),
    c.env.DB.prepare(`SELECT COUNT(*) AS count, COALESCE(SUM(t.total),0) AS total FROM tickets t ${whereSql}`).bind(...args),
  ]);
  const a = (agg.results[0] ?? { count: 0, total: 0, fondo_total: 0 }) as { count: number; total: number; fondo_total: number };
  // Fund outflows apart: `total` matches the liquidaciones' "Total de Gastos".
  return c.json({ rows: rows.results, count: a.count, total: a.total, fondo_total: a.fondo_total, page, pageSize: PAGE_SIZE });
});

api.get("/tickets/:id", async (c) => {
  const t = await c.env.DB.prepare(
    `SELECT t.id, t.kind, t.letra, t.fecha, t.proveedor, t.cuit, t.tipo_cmp, t.pto_vta, t.nro_cmp, t.cae, t.total,
            t.medio_pago, t.descripcion, t.period_id, t.subcategoria, t.source, t.confidence, t.verified,
            t.page_ids_json, t.document_id
     FROM tickets t WHERE t.id = ?1`,
  )
    .bind(c.req.param("id"))
    .first<{ page_ids_json: string } & Record<string, unknown>>();
  if (!t) return c.json({ error: "not_found" }, 404);
  const [items, lines] = await c.env.DB.batch([
    c.env.DB.prepare("SELECT descripcion, cantidad, importe FROM ticket_items WHERE ticket_id = ?1 ORDER BY id").bind(t.id),
    c.env.DB.prepare(
      `SELECT e.id, e.period_id, e.rubro, e.concepto, e.detalle, e.importe, l.score, l.status
       FROM expense_ticket_links l JOIN expense_lines e ON e.id = l.expense_line_id
       WHERE l.ticket_id = ?1 AND l.status != 'rejected' ORDER BY e.importe DESC`,
    ).bind(t.id),
  ]);
  const { page_ids_json, ...rest } = t;
  return c.json({ ...rest, pages: await publicPages(c.env, page_ids_json), items: items.results, lines: lines.results });
});

// ---- Dashboard and saved analyses --------------------------------------------

api.get("/stats/monthly", async (c) => {
  const { results } = await c.env.DB.prepare(
    `SELECT p.id, COALESCE(p.total, (SELECT SUM(importe) FROM expense_lines e WHERE e.period_id = p.id AND e.fondo = 0)) AS gastos,
            p.ingresos, p.egresos, p.saldo_inicial, p.saldo_final,
            (SELECT COUNT(*) FROM tickets t JOIN documents d ON d.id = t.document_id WHERE d.period = p.id) AS receipts,
            (SELECT COALESCE(SUM(e.importe),0) FROM expense_lines e WHERE e.period_id = p.id AND e.fondo = 0 AND ${BACKED("e")}) AS con_comprobante,
            (SELECT COUNT(*) FROM expense_lines e WHERE e.period_id = p.id AND e.fondo = 0 AND NOT ${BACKED("e")}) AS lineas_sin_comprobante,
            -- Raw sums for "liquidación vs comprobantes": every line (fund-paid too) against every
            -- receipt of the month's legajo, matched or not; presupuestos apart.
            (SELECT COALESCE(SUM(e.importe),0) FROM expense_lines e WHERE e.period_id = p.id) AS gastos_total,
            (SELECT COALESCE(SUM(t.total),0) FROM tickets t JOIN documents d ON d.id = t.document_id
              WHERE d.period = p.id AND t.kind <> 'presupuesto') AS comprobantes,
            (SELECT COALESCE(SUM(t.total),0) FROM tickets t JOIN documents d ON d.id = t.document_id
              WHERE d.period = p.id AND t.kind = 'presupuesto') AS presupuestos
     FROM periods p ORDER BY p.id`,
  ).all();
  return c.json(results);
});

api.get("/stats/rubros", async (c) => {
  const { results } = await c.env.DB.prepare(
    "SELECT period_id AS period, rubro, SUM(importe) AS total FROM expense_lines WHERE fondo = 0 GROUP BY period_id, rubro ORDER BY period_id, rubro",
  ).all();
  return c.json(results);
});

api.get("/stats/proveedores", async (c) => {
  const { results } = await c.env.DB.prepare(
    `SELECT COALESCE(t.proveedor, 'Sin identificar') AS proveedor, COUNT(*) AS comprobantes, SUM(t.total) AS total
     FROM tickets t GROUP BY 1 ORDER BY total DESC LIMIT 8`,
  ).all();
  return c.json(results);
});

// A Map, not an object literal: `ANALYSES["constructor"]` on a plain object resolves to
// Object, and Object(env) would serialise the whole environment (SESSION_SECRET included).
// Handlers only ever receive the database.
type DB = Env["DB"];
const ANALYSES = new Map<string, (db: DB) => Promise<unknown>>(Object.entries({
  // "Taxis reintegrados al encargado": receipts tagged movilidad/taxi, by month.
  "taxis-encargado": async (db: DB) => {
    const { results } = await db.prepare(
      `SELECT t.id, t.fecha, t.hora, t.period_id, t.proveedor, t.descripcion, t.total, t.verified, ${PUBLIC_PAGE("t.page_id")} AS page_id
       FROM tickets t
       JOIN entity_tags et ON et.entity_type = 'ticket' AND et.entity_id = t.id
       JOIN tags g ON g.id = et.tag_id AND g.name = 'movilidad/taxi'
       ORDER BY t.fecha, t.hora`,
    ).all();
    return { items: results };
  },
  // Spend per rubro and year.
  "rubro-por-anio": async (db: DB) => {
    const { results } = await db.prepare(
      `SELECT substr(period_id, 1, 4) AS anio, rubro, SUM(importe) AS total, COUNT(DISTINCT period_id) AS meses
       FROM expense_lines WHERE fondo = 0 GROUP BY anio, rubro ORDER BY anio, total DESC`,
    ).all();
    return { rows: results };
  },
  // Lines with neither a receipt nor a bank payment, only for periods with uploaded evidence.
  "sin-comprobante": async (db: DB) => {
    const { results } = await db.prepare(
      `SELECT e.id, e.period_id, e.rubro, e.concepto, e.detalle, e.importe,
              ${LACKS_RECEIPT("e")} AS falta_comprobante, ${LACKS_PAYMENT("e")} AS falta_pago
       FROM expense_lines e
       WHERE e.period_id IN (${EVIDENCE_PERIODS})
         AND NOT ${BACKED("e")}
       ORDER BY e.period_id DESC, e.importe DESC`,
    ).all();
    const { results: periods } = await db.prepare(
      `SELECT period_id AS id FROM (${EVIDENCE_PERIODS}) ORDER BY 1`,
    ).all();
    const { results: ledger } = await db.prepare(`${LEDGER} ORDER BY m.fecha, m.orden`).all<LedgerRow>();
    const byLine = new Map<number, ReturnType<typeof ledgerEntry>[]>();
    for (const r of ledger) byLine.set(r.expense_line_id, [...(byLine.get(r.expense_line_id) ?? []), ledgerEntry(r)]);
    const items = (results as { id: number }[]).map((e) => ({ ...e, diario: byLine.get(e.id) ?? [] }));
    return { items, periods_with_receipts: periods.map((p) => (p as { id: string }).id) };
  },
  // Bank debits not linked to any expense line (yet): transfers between the consortium's own
  // accounts, payments the matcher could not pair, and the month's grouped bank charges.
  "movimientos-sin-gasto": async (db: DB) => {
    const { results } = await db.prepare(
      `SELECT b.id, b.period_id, b.fecha, b.banco, b.descripcion, b.importe, b.kind, b.items_json,
              b.cheque_numero, b.cheque_fecha_pago, ${PUBLIC_PAGE("b.page_id")} AS page_id
       FROM bank_movements b
       WHERE NOT EXISTS (SELECT 1 FROM expense_payment_links l WHERE l.movement_id = b.id AND ${COVERED})
       ORDER BY b.fecha DESC, b.importe DESC`,
    ).all();
    const { results: totals } = await db.prepare(
      `SELECT b.period_id AS id, SUM(b.importe) AS total,
              SUM(CASE WHEN EXISTS (SELECT 1 FROM expense_payment_links l WHERE l.movement_id = b.id AND ${COVERED}) THEN b.importe ELSE 0 END) AS vinculado
       FROM bank_movements b WHERE b.kind != 'cheque' GROUP BY b.period_id ORDER BY 1`,
    ).all();
    const items = results.map((r) => {
      const { items_json, ...rest } = r as { items_json: string } & Record<string, unknown>;
      return { ...rest, items: JSON.parse(items_json || "[]") };
    });
    return { items, periods: totals };
  },
}));

api.get("/analyses/:slug", async (c) => {
  const fn = ANALYSES.get(c.req.param("slug"));
  if (!fn) return c.json({ error: "not_found" }, 404);
  return c.json(await fn(c.env.DB));
});

// ---- Movimientos: every bank debit with the gasto it paid and that gasto's receipts ---------
// One month (the latest by default) or `period=todos`. Only money that left the account:
// credits are never stored one by one.

api.get("/movements", async (c) => {
  const asked = c.req.query("period") ?? "";
  if (asked && asked !== "todos" && !/^\d{4}-\d{2}$/.test(asked)) return c.json({ error: "bad period" }, 400);
  const [months, first] = await c.env.DB.batch([
    c.env.DB.prepare("SELECT DISTINCT period_id AS id FROM bank_movements ORDER BY 1 DESC"),
    c.env.DB.prepare("SELECT MIN(id) AS id FROM periods"),
  ]);
  const meses = (months.results as { id: string }[]).map((m) => m.id);
  const month = asked === "todos" ? "" : asked || (meses[0] ?? "");
  const IN_MONTH = "(?1 = '' OR b.period_id = ?1)";
  const [movements, lines, tickets, obs] = await c.env.DB.batch([
    c.env.DB.prepare(
      `SELECT b.id, b.period_id, b.fecha, b.banco, b.descripcion, b.importe, b.kind, b.items_json,
              b.cheque_numero, b.cheque_fecha_pago, ${PUBLIC_PAGE("b.page_id")} AS page_id,
              EXISTS (SELECT 1 FROM expense_payment_links l WHERE l.movement_id = b.id AND ${COVERED}) AS vinculado
       FROM bank_movements b WHERE ${IN_MONTH} ORDER BY b.fecha DESC, b.importe DESC, b.id`,
    ).bind(month),
    c.env.DB.prepare(
      `SELECT x.movement_id, e.id, e.period_id, e.rubro, e.concepto, e.detalle, e.importe, x.score, x.status,
              (SELECT COUNT(*) FROM expense_payment_links l WHERE l.expense_line_id = e.id AND l.status != 'rejected') AS pagos,
              ${LACKS_RECEIPT("e")} AS falta_comprobante
       FROM bank_movements b JOIN expense_payment_links x ON x.movement_id = b.id JOIN expense_lines e ON e.id = x.expense_line_id
       WHERE x.status != 'rejected' AND ${IN_MONTH} ORDER BY e.importe DESC, e.id`,
    ).bind(month),
    c.env.DB.prepare(
      `SELECT DISTINCT r.expense_line_id, t.id, t.kind, t.letra, t.fecha, t.proveedor, t.total, r.score, r.status
       FROM bank_movements b JOIN expense_payment_links x ON x.movement_id = b.id AND x.status != 'rejected'
       JOIN expense_ticket_links r ON r.expense_line_id = x.expense_line_id AND r.status != 'rejected'
       JOIN tickets t ON t.id = r.ticket_id
       WHERE ${IN_MONTH} ORDER BY t.total DESC, t.id`,
    ).bind(month),
    c.env.DB.prepare(
      `SELECT b.id AS movement_id, o.id, o.titulo
       FROM observations o, json_each(o.movement_ids_json) j JOIN bank_movements b ON b.id = j.value
       WHERE ${IN_MONTH} ORDER BY o.id`,
    ).bind(month),
  ]);
  type Row = Record<string, unknown>;
  const group = (rows: unknown[], key: string) => {
    const m = new Map<unknown, Row[]>();
    for (const r of rows as Row[]) {
      const { [key]: k, ...rest } = r;
      const list = m.get(k);
      if (list) list.push(rest);
      else m.set(k, [rest]);
    }
    return m;
  };
  const ticketsOf = group(tickets.results, "expense_line_id");
  const linesOf = group(lines.results, "movement_id");
  const obsOf = group(obs.results, "movement_id");
  return c.json({
    period: month || null,
    meses,
    primera_liquidacion: (first.results[0] as { id: string | null } | undefined)?.id ?? null,
    movimientos: (movements.results as Row[]).map(({ items_json, ...m }) => ({
      ...m,
      items: JSON.parse((items_json as string) || "[]"),
      gastos: (linesOf.get(m.id) ?? []).map((e) => ({ ...e, comprobantes: ticketsOf.get(e.id) ?? [] })),
      observaciones: obsOf.get(m.id) ?? [],
    })),
  });
});

// ---- Auditor's observations about the administration (pipeline/alas3/observations.py) ----

const OBS_STATES = new Set(["abierta", "enviada", "respondida", "resuelta", "descartada"]);

api.get("/observations", async (c) => {
  const period = c.req.queries("period")?.slice(0, MAX_FILTER_VALUES) ?? [];
  const estado = (c.req.queries("estado") ?? []).filter((s) => OBS_STATES.has(s));
  const where: string[] = [];
  const args: unknown[] = [];
  const inList = (col: string, vals: string[]) => {
    where.push(`${col} IN (${vals.map((_, i) => `?${args.length + i + 1}`).join(",")})`);
    args.push(...vals);
  };
  if (period.length) inList("o.period_id", period);
  if (estado.length) inList("o.estado", estado);
  const cond = where.length ? `WHERE ${where.join(" AND ")}` : "";
  // Referenced gastos, receipts and payments, only those that are published (a reference to
  // something private or gone simply does not show).
  const [obs, lines, tickets, movements] = await c.env.DB.batch([
    c.env.DB.prepare(
      `SELECT o.id, o.period_id, o.tipo, o.titulo, o.detalle, o.importe, o.estado, o.fecha, o.respuesta, o.fecha_respuesta
       FROM observations o ${cond} ORDER BY o.period_id DESC, o.id`,
    ).bind(...args),
    c.env.DB.prepare(
      `SELECT o.id AS obs, e.id, e.period_id, e.rubro, e.concepto, e.detalle, e.importe
       FROM observations o, json_each(o.line_ids_json) j JOIN expense_lines e ON e.id = j.value ${cond}`,
    ).bind(...args),
    c.env.DB.prepare(
      `SELECT o.id AS obs, t.id, t.fecha, t.proveedor, t.descripcion, t.total
       FROM observations o, json_each(o.ticket_ids_json) j JOIN tickets t ON t.id = j.value ${cond}`,
    ).bind(...args),
    c.env.DB.prepare(
      `SELECT o.id AS obs, b.id, b.fecha, b.descripcion, b.importe
       FROM observations o, json_each(o.movement_ids_json) j JOIN bank_movements b ON b.id = j.value ${cond}`,
    ).bind(...args),
  ]);
  const group = (rows: Record<string, unknown>[]) => {
    const m = new Map<unknown, Record<string, unknown>[]>();
    for (const { obs: o, ...rest } of rows) m.set(o, [...(m.get(o) ?? []), rest]);
    return m;
  };
  const [gl, gt, gm] = [lines, tickets, movements].map((r) => group(r.results as Record<string, unknown>[]));
  return c.json(
    (obs.results as Record<string, unknown>[]).map((o) => ({
      ...o,
      lines: gl.get(o.id) ?? [],
      tickets: gt.get(o.id) ?? [],
      movements: gm.get(o.id) ?? [],
    })),
  );
});

// ---- Preguntas de los vecinos (db/migrations/0012_preguntas.sql) ----------------------------

// Question links point inside the site only; anything else is dropped (defense in depth: the
// pipeline already refuses them).
const SITE_ROUTE = /^\/(gastos|comprobantes|balance|observaciones|actas|reglamento|paginas\/|asamblea|preguntas|buscar|salones|diario|movimientos)/;

api.get("/preguntas", async (c) => {
  const [preguntas, obs] = await c.env.DB.batch([
    c.env.DB.prepare(
      `SELECT p.id, p.fecha, p.pregunta, p.resumen, p.puntos_json, p.links_json, p.vista, p.verified, ${PREGUNTA_VOTES}
       FROM preguntas p ORDER BY p.orden`,
    ).bind(await voterKey(c.env, c.env.session)),
    c.env.DB.prepare(
      `SELECT DISTINCT p.id AS pregunta, o.id, o.titulo, o.estado FROM preguntas p, json_each(p.observation_ids_json) j
       JOIN observations o ON o.id = j.value`,
    ),
  ]);
  type Row = { id: string; fecha: string; pregunta: string; resumen: string; puntos_json: string; links_json: string; vista: string | null; verified: number; votos: number; mi_voto: number };
  type Obs = { pregunta: string; id: string; titulo: string; estado: string };
  c.header("Cache-Control", "no-store"); // mi_voto is the viewer's own
  return c.json(
    (preguntas.results as Row[]).map((p) => ({
      id: p.id,
      fecha: p.fecha,
      pregunta: p.pregunta,
      resumen: p.resumen,
      puntos: parse(p.puntos_json, []) as string[],
      links: (parse(p.links_json, []) as { label: string; to: string }[]).filter((l) => typeof l.to === "string" && SITE_ROUTE.test(l.to)),
      observaciones: (obs.results as Obs[]).filter((o) => o.pregunta === p.id).map(({ id, titulo, estado }) => ({ id, titulo, estado })),
      // Only a live table the server offers (ANALYSES); anything else shows the answer alone.
      vista: p.vista && ANALYSES.has(p.vista) ? p.vista : null,
      verified: p.verified,
      votos: p.votos,
      mi_voto: p.mi_voto === 1,
    })),
  );
});

// ---- Balance del ejercicio (db/migrations/0011_balance.sql) --------------------------------

api.get("/balances", async (c) => {
  const { results } = await c.env.DB.prepare(
    "SELECT id, desde, hasta, version, total_gastos, saldo_final, verified FROM balances ORDER BY id DESC",
  ).all();
  return c.json(results);
});

const parse = (s: unknown, fallback: unknown) => {
  try {
    return typeof s === "string" ? JSON.parse(s) : fallback;
  } catch {
    return fallback;
  }
};

api.get("/balances/:id", async (c) => {
  const id = c.req.param("id");
  if (!/^\d{4}-\d{2}$/.test(id)) return c.json({ error: "not found" }, 404);
  const [head, rows, lines, obs, meses, latest] = await c.env.DB.batch([
    c.env.DB.prepare("SELECT * FROM balances WHERE id = ?1").bind(id),
    c.env.DB.prepare(
      `SELECT r.id, r.seccion, r.rubro, r.orden, r.concepto, r.detalle, r.importe, r.liquidaciones, r.origen_json,
              r.meses_json, r.nota, r.observation_ids_json
       FROM balance_rows r WHERE r.balance_id = ?1 ORDER BY r.orden`,
    ).bind(id),
    // The published lines behind each row, with the same backing rules as Gastos / Preguntas.
    c.env.DB.prepare(
      `SELECT bl.row_id, e.id, e.period_id, e.concepto, e.detalle, e.importe, e.fondo, e.verified,
              ${BACKED("e")} AS respaldado, ${LACKS_RECEIPT("e")} AS falta_comprobante, ${LACKS_PAYMENT("e")} AS falta_pago
       FROM balance_rows r JOIN balance_row_lines bl ON bl.row_id = r.id JOIN expense_lines e ON e.id = bl.expense_line_id
       WHERE r.balance_id = ?1 ORDER BY e.period_id, e.importe DESC`,
    ).bind(id),
    c.env.DB.prepare(
      `SELECT DISTINCT o.id, o.titulo, o.estado FROM balance_rows r, json_each(r.observation_ids_json) j
       JOIN observations o ON o.id = j.value WHERE r.balance_id = ?1`,
    ).bind(id),
    // Declared income vs the bank, building totals only (ingresos.py).
    c.env.DB.prepare(
      `SELECT m.period, m.declarado, m.banco
       FROM ingresos_meses m JOIN balances b ON b.id = ?1 WHERE m.period >= b.desde ORDER BY m.period`,
    ).bind(id),
    c.env.DB.prepare("SELECT MAX(id) AS id FROM balances"),
  ]);
  const b = head.results[0] as Record<string, unknown> | undefined;
  if (!b) return c.json({ error: "not found" }, 404);
  const byRow = new Map<unknown, Record<string, unknown>[]>();
  for (const { row_id, ...l } of lines.results as Record<string, unknown>[]) byRow.set(row_id, [...(byRow.get(row_id) ?? []), l]);
  const obsById = new Map((obs.results as { id: string }[]).map((o) => [o.id, o]));
  const { cierre_json, rubros_json, secciones_json, ...rest } = b;
  const ingresos = meses.results as { period: string }[];
  return c.json({
    ...rest,
    cierre: parse(cierre_json, []),
    rubros: parse(rubros_json, []),
    secciones: parse(secciones_json, {}),
    ingresos: ingresos.filter((m) => m.period <= String(b.hasta)),
    // Months after the latest balance have no balance yet: shown with it.
    ingresos_en_curso: (latest.results[0] as { id: string }).id === id ? ingresos.filter((m) => m.period > String(b.hasta)) : [],
    rows: (rows.results as Record<string, unknown>[]).map(({ origen_json, meses_json, observation_ids_json, ...r }) => {
      const ls = byRow.get(r.id) ?? [];
      return {
        ...r,
        origen: parse(origen_json, []),
        meses: parse(meses_json, []),
        observaciones: (parse(observation_ids_json, []) as string[]).map((o) => obsById.get(o)).filter(Boolean),
        lines: ls,
        respaldado: ls.reduce((s, l) => s + (l.respaldado ? Number(l.importe) : 0), 0),
      };
    }),
  });
});

// ---- Salones: cash books of the Quincho and the SUM (db/migrations/0015_salones.sql) --------

api.get("/salones", async (c) => {
  const [salones, movimientos, obs] = await c.env.DB.batch([
    c.env.DB.prepare(
      `SELECT id, nombre, resumen, saldo, saldo_fecha, folios_faltantes_json, reservas_con_papel, reservas_sin_papel,
              reservas_no_comparables, verified FROM salones ORDER BY orden`,
    ),
    c.env.DB.prepare(
      `SELECT salon_id, id, folio, fecha, ejercicio, tipo, detalle, ingreso, egreso, saldo, diferencia, cantidad, nota, dudoso, tras_falta
       FROM salon_movimientos ORDER BY salon_id, orden`,
    ),
    c.env.DB.prepare(
      `SELECT DISTINCT s.id AS salon_id, o.id, o.titulo, o.estado FROM salones s, json_each(s.observation_ids_json) j
       JOIN observations o ON o.id = j.value ORDER BY o.id`,
    ),
  ]);
  const of = (rows: unknown[], id: unknown) =>
    (rows as Record<string, unknown>[]).filter((r) => r.salon_id === id).map(({ salon_id: _, ...r }) => r);
  return c.json(
    (salones.results as Record<string, unknown>[]).map(({ folios_faltantes_json, ...s }) => ({
      ...s,
      folios_faltantes: parse(folios_faltantes_json, []),
      observaciones: of(obs.results, s.id),
      movimientos: of(movimientos.results, s.id),
    })),
  );
});

// ---- Libro diario: the administrator's ledger (db/migrations/0019_diario.sql) ----------------
// Unit and P.H. number, never a name. One month (the latest by default), or every month of a unit.

api.get("/diario", async (c) => {
  const period = c.req.query("period") ?? "";
  const unidad = c.req.query("unidad") ?? "";
  if (period && !/^\d{4}-\d{2}$/.test(period)) return c.json({ error: "bad period" }, 400);
  if (unidad.length > 10) return c.json({ error: "bad unidad" }, 400);
  const [meses, unidades] = await c.env.DB.batch([
    c.env.DB.prepare("SELECT period, saldo_inicial, saldo_final FROM diario_meses ORDER BY period DESC"),
    // Apartments by P.H. number; what is not an apartment ("C. 209") last.
    c.env.DB.prepare(
      "SELECT DISTINCT unidad, ph FROM diario_movimientos WHERE unidad IS NOT NULL ORDER BY instr(unidad, '/') = 0, ph",
    ),
  ]);
  const month = period || (unidad ? "" : ((meses.results[0] as { period: string } | undefined)?.period ?? ""));
  const { results } = await c.env.DB.prepare(
    `SELECT id, period, fecha, unidad, ph, periodo_pagado, codigo, concepto, importe, saldo FROM diario_movimientos
     WHERE (?1 = '' OR period = ?1) AND (?2 = '' OR unidad = ?2) ORDER BY period DESC, orden`,
  ).bind(month, unidad).all();
  return c.json({ period: month || null, meses: meses.results, unidades: unidades.results, movimientos: results });
});

api.get("/reglamento", async (c) => {
  const { results } = await c.env.DB.prepare(
    // A document with replaced articles goes last; then the newest first.
    `SELECT a.id, a.numero, a.titulo, a.verified, a.vigente, a.nota, a.document_id, d.title AS document_title
     FROM reglamento_articles a LEFT JOIN documents d ON d.id = a.document_id
     ORDER BY (SELECT MIN(b.vigente) FROM reglamento_articles b WHERE b.document_id = a.document_id) DESC,
              a.document_id DESC, a.orden`,
  ).all();
  return c.json(results);
});

api.get("/reglamento/:id", async (c) => {
  const row = await c.env.DB.prepare(
    `SELECT a.id, a.numero, a.orden, a.titulo, a.texto, a.page_ids_json, a.verified, a.vigente, a.nota, a.document_id,
            d.title AS document_title
     FROM reglamento_articles a LEFT JOIN documents d ON d.id = a.document_id WHERE a.id = ?1`,
  )
    .bind(c.req.param("id"))
    .first<{ page_ids_json: string } & Record<string, unknown>>();
  if (!row) return c.json({ error: "not_found" }, 404);
  const ids = (JSON.parse(row.page_ids_json) as number[]).filter(Number.isInteger);
  let pages: unknown[] = [];
  if (ids.length) {
    const placeholders = ids.map((_, i) => `?${i + 1}`).join(",");
    pages = (
      await c.env.DB.prepare(
        `SELECT id, document_id, page_no FROM pages WHERE restricted = 0 AND id IN (${placeholders}) ORDER BY page_no`,
      )
        .bind(...ids)
        .all()
    ).results;
  }
  const { page_ids_json: _drop, ...rest } = row;
  return c.json({ ...rest, pages });
});

api.get("/search", async (c) => {
  const fts = toFtsQuery(c.req.query("q") ?? "");
  if (!fts) return c.json([]);
  // \u0002 / \u0003 mark hits; the client renders them as <mark> without innerHTML.
  const { results } = await c.env.DB.prepare(
    `SELECT s.entity_type, s.entity_id, s.page_id, s.title,
            snippet(search_fts, 4, char(2), char(3), '…', 16) AS snippet,
            pg.document_id, pg.page_no
     FROM search_fts s
     LEFT JOIN pages pg ON pg.id = s.page_id
     WHERE search_fts MATCH ?1 AND (s.page_id IS NULL OR pg.restricted = 0)
     ORDER BY rank LIMIT 40`,
  )
    .bind(fts)
    .all();
  return c.json(results);
});

api.get("/documents", async (c) => {
  const { results } = await c.env.DB.prepare(
    "SELECT id, kind, period, title, pages FROM documents ORDER BY kind, period DESC, id",
  ).all();
  return c.json(results);
});

api.get("/pages/:id", async (c) => {
  const page = await c.env.DB.prepare(
    `SELECT pg.id, pg.document_id, pg.page_no, pg.text, pg.ocr_engine,
            d.title AS document_title, d.kind AS document_kind, d.period, d.pages AS document_pages
     FROM pages pg JOIN documents d ON d.id = pg.document_id
     WHERE pg.id = ?1 AND pg.restricted = 0`,
  )
    .bind(c.req.param("id"))
    .first<{ document_id: number; page_no: number } & Record<string, unknown>>();
  if (!page) return c.json({ error: "not_found" }, 404);
  const { results } = await c.env.DB.prepare(
    `SELECT id, page_no FROM pages WHERE document_id = ?1 AND restricted = 0
       AND page_no IN (?2, ?3)`,
  )
    .bind(page.document_id, page.page_no - 1, page.page_no + 1)
    .all<{ id: number; page_no: number }>();
  return c.json({
    ...page,
    prev_id: results.find((r) => r.page_no === page.page_no - 1)?.id ?? null,
    next_id: results.find((r) => r.page_no === page.page_no + 1)?.id ?? null,
  });
});

async function streamObject(env: Env, key: string, contentType: string, filename?: string): Promise<Response> {
  const obj = await env.FILES.get(key);
  if (!obj) return Response.json({ error: "not_found" }, { status: 404 });
  const headers = new Headers({
    "Content-Type": contentType,
    "Cache-Control": "private, no-cache", // revalidate: revoked sessions/restricted pages must not keep reading
  });
  if (filename) headers.set("Content-Disposition", `inline; filename="${filename.replace(/[^\w.-]/g, "_")}"`);
  return new Response(obj.body as unknown as ReadableStream, { headers });
}

api.get("/files/page/:id", async (c) => {
  const row = await c.env.DB.prepare("SELECT r2_key_img FROM pages WHERE id = ?1 AND restricted = 0")
    .bind(c.req.param("id"))
    .first<{ r2_key_img: string }>();
  if (!row) return c.json({ error: "not_found" }, 404);
  return streamObject(c.env, row.r2_key_img, "image/webp");
});

api.get("/files/doc/:id", async (c) => {
  // r2_key_pdf always points at the published copy, in which restricted pages are blanked.
  const row = await c.env.DB.prepare("SELECT r2_key_pdf, title FROM documents WHERE id = ?1")
    .bind(c.req.param("id"))
    .first<{ r2_key_pdf: string; title: string }>();
  if (!row) return c.json({ error: "not_found" }, 404);
  return streamObject(c.env, row.r2_key_pdf, "application/pdf", `${row.title}.pdf`);
});

// ---- Actas (minutes book, pipeline/alas3/actas.py) --------------------------------

api.get("/actas", async (c) => {
  const [actas, items] = await c.env.DB.batch([
    c.env.DB.prepare(
      `SELECT id, numero, fecha, tipo, resumen, verified FROM actas ORDER BY fecha DESC, numero DESC`,
    ),
    c.env.DB.prepare(
      `SELECT i.acta_id, i.id, i.tipo, i.texto, i.importe FROM acta_items i ORDER BY i.acta_id, i.orden`,
    ),
  ]);
  const byActa = new Map<unknown, Record<string, unknown>[]>();
  for (const { acta_id, ...it } of items.results as Record<string, unknown>[]) {
    byActa.set(acta_id, [...(byActa.get(acta_id) ?? []), it]);
  }
  return c.json(
    (actas.results as Record<string, unknown>[]).map((a) => ({ ...a, items: byActa.get(a.id) ?? [] })),
  );
});

api.get("/actas/:id", async (c) => {
  const id = c.req.param("id");
  const acta = await c.env.DB.prepare(
    `SELECT id, numero, fecha, tipo, resumen, asistentes_json, page_ids_json, verified FROM actas WHERE id = ?1`,
  )
    .bind(id)
    .first<{ asistentes_json: string; page_ids_json: string } & Record<string, unknown>>();
  if (!acta) return c.json({ error: "not_found" }, 404);
  const [items, lines, obs] = await c.env.DB.batch([
    c.env.DB.prepare(
      `SELECT id, orden, tipo, texto, importe, period_id FROM acta_items WHERE acta_id = ?1 ORDER BY orden`,
    ).bind(id),
    c.env.DB.prepare(
      `SELECT x.acta_item_id AS item, e.id, e.period_id, e.rubro, e.concepto, e.detalle, e.importe
       FROM acta_items i JOIN acta_expense_links x ON x.acta_item_id = i.id JOIN expense_lines e ON e.id = x.expense_line_id
       WHERE i.acta_id = ?1 ORDER BY e.period_id, e.importe DESC`,
    ).bind(id),
    c.env.DB.prepare(
      `SELECT i.id AS item, o.id, o.titulo, o.estado
       FROM acta_items i, json_each(i.observation_ids_json) j JOIN observations o ON o.id = j.value
       WHERE i.acta_id = ?1`,
    ).bind(id),
  ]);
  const group = (rows: Record<string, unknown>[]) => {
    const m = new Map<unknown, Record<string, unknown>[]>();
    for (const { item, ...rest } of rows) m.set(item, [...(m.get(item) ?? []), rest]);
    return m;
  };
  const gl = group(lines.results as Record<string, unknown>[]);
  const go = group(obs.results as Record<string, unknown>[]);
  const { asistentes_json, page_ids_json, ...rest } = acta;
  return c.json({
    ...rest,
    asistentes: JSON.parse(asistentes_json) as string[],
    // Reading order of the folios, restricted ones dropped.
    pages: await orderedPublicPages(c.env, page_ids_json),
    items: (items.results as Record<string, unknown>[]).map((it) => ({
      ...it,
      gastos: gl.get(it.id) ?? [],
      observaciones: go.get(it.id) ?? [],
    })),
  });
});

async function orderedPublicPages(env: Env, json: string) {
  const ids = (JSON.parse(json) as unknown[]).filter((x): x is number => Number.isInteger(x)).slice(0, 50);
  const pages = await publicPages(env, json);
  const pos = new Map(ids.map((id, i) => [id, i]));
  return pages.sort((a, b) => (pos.get(a.id) ?? 0) - (pos.get(b.id) ?? 0));
}

api.route("/preguntas", votes);
api.route("/", comments);
api.route("/asamblea", asamblea);

api.all("*", (c) => c.json({ error: "not_found" }, 404));
