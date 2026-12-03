// Behaviour test against the locally installed Paperclip server package.
//
// It never patches the package. It imports the package's own accounting code
// and runs it on a throwaway embedded PostgreSQL database that the package
// itself provides for its tests. The live Paperclip database is never opened.
//
// Without the package (for example on GitHub CI) every test here is skipped.
// Set PAPERCLIP_SERVER_DIR to pick a package; otherwise ~/.npm/_npx is searched.
//
// Run: node --test paperclip/tests/legacy_maliyet_paket.test.mjs
import { randomUUID } from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createRequire } from "node:module";
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";

const require = createRequire(import.meta.url);
const { markLegacyRunsSql } = require("../legacy_maliyet_duzelt.cjs");

function findServerDir() {
  if (process.env.PAPERCLIP_SERVER_DIR) return process.env.PAPERCLIP_SERVER_DIR;
  const root = path.join(os.homedir(), ".npm", "_npx");
  if (!fs.existsSync(root)) return null;
  for (const dir of fs.readdirSync(root)) {
    const candidate = path.join(root, dir, "node_modules", "@paperclipai", "server");
    if (fs.existsSync(path.join(candidate, "dist", "services", "run-cost-accounting.js"))) return candidate;
  }
  return null;
}

const serverDir = findServerDir();
const skip = serverDir ? false : "Paperclip server package is not installed here";
let pkg = null;
let database = null;
let db = null;

before(async () => {
  if (skip) return;
  const load = (rel) => import(pathToFileURL(path.join(serverDir, rel)).href);
  const dbDir = path.join(serverDir, "..", "db", "dist", "index.js");
  const [accounting, dbModule, orm] = await Promise.all([
    load("dist/services/run-cost-accounting.js"),
    import(pathToFileURL(dbDir).href),
    import(pathToFileURL(path.join(serverDir, "..", "..", "drizzle-orm", "index.js")).href),
  ]);
  pkg = { ...accounting, ...dbModule, orm };
  const support = await pkg.getEmbeddedPostgresTestSupport();
  if (!support.supported) throw new Error("Embedded PostgreSQL is not supported here: " + (support.reason ?? "unknown"));
  database = await pkg.startEmbeddedPostgresTestDatabase("aja6344-legacy-");
  db = pkg.createDb(database.connectionString);
});

after(async () => {
  await database?.cleanup();
});

// A cancelled legacy run, as Paperclip 2026.1117.0 leaves it: the adapter's
// receipt never becomes ready, and a budget reservation is still held.
async function seedStuckLegacyRun({ minutesAgo }) {
  const { companies, agents, heartbeatRuns, budgetReservations } = pkg;
  const companyId = randomUUID(), agentId = randomUUID(), runId = randomUUID();
  const finishedAt = new Date(Date.now() - minutesAgo * 60_000);
  await db.insert(companies).values({ id: companyId, name: "Legacy", issuePrefix: "LGC" + companyId.slice(0, 4).toUpperCase() });
  await db.insert(agents).values({ id: agentId, companyId, name: "Legacy", role: "engineer", status: "idle", adapterType: "claude_local" });
  await db.insert(heartbeatRuns).values({ id: runId, companyId, agentId, invocationSource: "on_demand", status: "cancelled",
    runtimeMode: "legacy", costAccountingPending: true, finishedAt, updatedAt: finishedAt,
    usageJson: { accountingReceiptReady: false, provider: "anthropic", model: "claude-opus-4-1",
      billingType: "subscription_included", inputTokens: 1200, outputTokens: 300 } });
  await db.insert(budgetReservations).values({ companyId, runId, agentId, amountCents: 50, state: "held" });
  return { companyId, runId };
}

async function readState(runId) {
  const { heartbeatRuns, costEvents, budgetReservations } = pkg;
  const { eq } = pkg.orm;
  const [run] = await db.select().from(heartbeatRuns).where(eq(heartbeatRuns.id, runId));
  const events = await db.select().from(costEvents).where(eq(costEvents.heartbeatRunId, runId));
  const holds = await db.select().from(budgetReservations).where(eq(budgetReservations.runId, runId));
  return { run, events, holds };
}

// Known bug in Paperclip 2026.1117.0 (AJA-6265). The closure bound
// (closureEvidenceTimedOut in run-cost-accounting.js) only applies to runs whose
// runtimeMode is 'native'. A legacy run whose receipt is not ready therefore
// never becomes actionable: no cost event, and its reservation stays "held"
// forever. When a package release fixes this, this test starts passing and
// node reports the todo as passing; then drop the todo marker.
test("a cancelled legacy run is accounted after the closure bound", {
  skip,
  todo: "known bug in Paperclip 2026.1117.0: the closure bound only covers native runs (AJA-6265)",
}, async () => {
  const { runId } = await seedStuckLegacyRun({ minutesAgo: 60 });
  await pkg.reconcileRunCosts(db);
  const { run, events, holds } = await readState(runId);
  assert.ok(run.costAccountedAt, "run should be accounted after the bound");
  assert.equal(events.length, 1);
  assert.deepEqual(holds.map((h) => h.state), ["settled"]);
});

test("the package leaves a stuck legacy run unaccounted (the bug itself)", { skip }, async () => {
  const { runId } = await seedStuckLegacyRun({ minutesAgo: 60 });
  await pkg.reconcileRunCosts(db);
  const { run, events, holds } = await readState(runId);
  assert.equal(run.costAccountedAt, null);
  assert.equal(events.length, 0);
  assert.deepEqual(holds.map((h) => h.state), ["held"]);
});

test("after the repair mark, the package's own reconciler accounts the run and settles its hold", { skip }, async () => {
  const { runId } = await seedStuckLegacyRun({ minutesAgo: 60 });
  const recent = await seedStuckLegacyRun({ minutesAgo: 2 });
  const { sql } = pkg.orm;
  await db.execute(sql.raw(markLegacyRunsSql({ boundMinutes: 10 })));
  await pkg.reconcileRunCosts(db);

  const { run, events, holds } = await readState(runId);
  assert.ok(run.costAccountedAt, "marked run should be accounted");
  assert.equal(run.costAccountingPending, false);
  assert.equal(events.length, 1);
  assert.equal(events[0].inputTokens, 1200);
  assert.equal(events[0].outputTokens, 300);
  assert.equal(events[0].costCents, 0, "subscription usage is recorded at zero cost");
  assert.deepEqual(holds.map((h) => h.state), ["settled"]);
  assert.equal(run.usageJson.accountingManualRepair.issue, "AJA-6344");

  // A run inside the bound is left alone; Paperclip may still settle it.
  const young = await readState(recent.runId);
  assert.equal(young.run.costAccountedAt, null);
  assert.equal(young.run.usageJson.accountingCaptureFailed, undefined);
  assert.deepEqual(young.holds.map((h) => h.state), ["held"]);
});
