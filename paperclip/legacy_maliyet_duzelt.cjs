#!/usr/bin/env node
// One-off repair for legacy runs whose cost was never accounted (AJA-6344).
//
// Paperclip 2026.1117.0 bounds the wait for a run's final usage receipt only
// for native runs. A legacy run whose receipt never became ready
// (usageJson.accountingReceiptReady = false) stays "pending" forever: no cost
// event is written and its budget reservation stays "held" (AJA-6265).
//
// This script does not write cost events itself. It marks each stuck legacy
// run as a failed usage capture. Paperclip's own reconciler already bounds that
// case for legacy runs: past the same 10 minute closure bound it records the
// run's known usage (as unpriced or a lower-bound estimate) and settles the
// run's reservation in the same transaction. The mark also records
// usageJson.accountingManualRepair, so the repaired runs stay traceable.
//
// It also closes "held" reservations whose terminal run is already settled.
//
// Default: read only. It opens a read-only transaction and prints the plan.
// --uygula        write the marks and close orphan holds, in one transaction.
// --bekleme-dk N  only touch runs that ended at least N minutes ago (N >= 10).
//
// Environment: PAPERCLIP_PG_MODULE, PAPERCLIP_DB_PORT (as olu_calisma_kapat.cjs).
// Run on live data with --uygula only after approval; DevOps does that step.
const fs = require("fs");
const os = require("os");
const path = require("path");

const TERMINAL = "('succeeded', 'failed', 'cancelled', 'timed_out', 'interrupted')";
// Paperclip's ACCOUNTING_CLOSURE_TIMEOUT_MS: 7 minute reconnect grace + 3 minutes.
const PAPERCLIP_BOUND_MINUTES = 10;

function checkBound(boundMinutes) {
  if (!Number.isInteger(boundMinutes) || boundMinutes < PAPERCLIP_BOUND_MINUTES) {
    throw new Error(`--bekleme-dk en az ${PAPERCLIP_BOUND_MINUTES} olan bir tam sayı olmalı.`);
  }
  return boundMinutes;
}

function stuckLegacyRuns(boundMinutes) {
  return `r.runtime_mode = 'legacy'
    and r.status in ${TERMINAL}
    and r.cost_accounting_pending
    and r.cost_accounted_at is null
    and r.usage_json->>'accountingReceiptReady' = 'false'
    and r.usage_json->>'accountingCaptureFailed' is distinct from 'true'
    and coalesce(r.finished_at, r.updated_at) <= now() - interval '${checkBound(boundMinutes)} minutes'`;
}

function planSql({ boundMinutes }) {
  return `select r.status, count(*) as runs,
      (select count(*) from budget_reservations h where h.state = 'held' and h.run_id = any(array_agg(r.id))) as holds,
      coalesce(sum((r.usage_json->>'inputTokens')::numeric), 0) as input_tokens,
      coalesce(sum((r.usage_json->>'outputTokens')::numeric), 0) as output_tokens
    from heartbeat_runs r
    where ${stuckLegacyRuns(boundMinutes)}
    group by r.status order by r.status`;
}

function orphanHoldsWhere() {
  return `b.state = 'held'
    and r.status in ${TERMINAL}
    and (r.cost_accounting_pending = false or r.cost_accounted_at is not null)`;
}

function orphanPlanSql() {
  return `select case when r.cost_accounted_at is not null then 'settled' else 'released' end as state, count(*) as holds
    from budget_reservations b join heartbeat_runs r on r.id = b.run_id
    where ${orphanHoldsWhere()}
    group by 1 order by 1`;
}

function markLegacyRunsSql({ boundMinutes }) {
  const mark = JSON.stringify({
    accountingCaptureFailed: true,
    accountingManualRepair: { issue: "AJA-6344", reason: "legacy receipt never closes; settle known usage after the closure bound" },
  });
  return `update heartbeat_runs r
    set usage_json = coalesce(r.usage_json, '{}'::jsonb) || '${mark}'::jsonb
    where ${stuckLegacyRuns(boundMinutes)}`;
}

function closeOrphanHoldsSql() {
  return `update budget_reservations b
    set state = case when r.cost_accounted_at is not null then 'settled' else 'released' end, settled_at = now()
    from heartbeat_runs r
    where r.id = b.run_id and ${orphanHoldsWhere()}`;
}

const num = (value) => Number(value ?? 0);

async function run({ client, apply, boundMinutes, log = console.log }) {
  checkBound(boundMinutes);
  await client.query(apply ? "begin" : "begin transaction read only");
  try {
    const plan = (await client.query(planSql({ boundMinutes }))).rows;
    const orphans = (await client.query(orphanPlanSql())).rows;
    const runs = plan.reduce((sum, row) => sum + num(row.runs), 0);
    const holds = plan.reduce((sum, row) => sum + num(row.holds), 0);
    log(apply ? "Kip: --uygula. Betik veriye yazar." : "Kip: Yalnız okuma. Betik veriye yazmaz.");
    log(`Takılı legacy çalışma: ${runs}. Bu çalışmaların açık bütçe ayırması: ${holds}.`);
    for (const row of plan) {
      log(`  ${row.status}: ${num(row.runs)} çalışma, ${num(row.holds)} ayırma, ` +
        `${num(row.input_tokens)} giriş ve ${num(row.output_tokens)} çıkış token'ı.`);
    }
    const orphanCount = orphans.reduce((sum, row) => sum + num(row.holds), 0);
    log(`Çalışması zaten kapanmış açık ayırma: ${orphanCount}.`);
    for (const row of orphans) log(`  ${row.state} yapılacak: ${num(row.holds)}`);

    if (!apply) {
      await client.query("rollback");
      log("Yazmak için betiği --uygula seçeneğiyle çalıştırın. Bu adımı onaydan sonra DevOps yapar.");
      return { markedRuns: 0, closedHolds: 0 };
    }
    const marked = await client.query(markLegacyRunsSql({ boundMinutes }));
    const closed = await client.query(closeOrphanHoldsSql());
    await client.query("commit");
    log(`İşaretlenen çalışma: ${marked.rowCount}. Kapatılan ayırma: ${closed.rowCount}.`);
    log("Paperclip işaretli çalışmaları kendi maliyet kaydına alır. Ayırmalarını da o kapatır.");
    return { markedRuns: marked.rowCount, closedHolds: closed.rowCount };
  } catch (error) {
    await client.query("rollback").catch(() => {});
    throw error;
  }
}

function parseArgs(argv) {
  const options = { apply: false, boundMinutes: PAPERCLIP_BOUND_MINUTES };
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === "--uygula") options.apply = true;
    else if (argv[i] === "--bekleme-dk") options.boundMinutes = checkBound(Number(argv[++i]));
    else throw new Error(`Bilinmeyen seçenek: ${argv[i]}`);
  }
  return options;
}

function findPgModule() {
  if (process.env.PAPERCLIP_PG_MODULE) return process.env.PAPERCLIP_PG_MODULE;
  const root = path.join(os.homedir(), ".npm", "_npx");
  for (const dir of fs.readdirSync(root)) {
    const modules = path.join(root, dir, "node_modules");
    if (fs.existsSync(path.join(modules, "@paperclipai")) && fs.existsSync(path.join(modules, "pg"))) {
      return path.join(modules, "pg");
    }
  }
  throw new Error("pg modülü bulunamadı. PAPERCLIP_PG_MODULE değişkenini verin.");
}

async function main() {
  let options;
  try {
    options = parseArgs(process.argv.slice(2));
  } catch (error) {
    console.error("legacy_maliyet_duzelt: " + error.message);
    process.exit(2);
  }
  const { Client } = require(findPgModule());
  const client = new Client({
    host: "127.0.0.1", port: Number(process.env.PAPERCLIP_DB_PORT || 54329),
    user: "paperclip", password: "paperclip", database: "paperclip",
  });
  await client.connect();
  try {
    await run({ client, ...options });
  } finally {
    await client.end();
  }
}

module.exports = { run, parseArgs, planSql, orphanPlanSql, markLegacyRunsSql, closeOrphanHoldsSql, PAPERCLIP_BOUND_MINUTES };

if (require.main === module) {
  main().catch((error) => { console.error("legacy_maliyet_duzelt: " + error.message); process.exit(1); });
}
