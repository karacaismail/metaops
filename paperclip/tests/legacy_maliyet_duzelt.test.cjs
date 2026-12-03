// Tests for paperclip/legacy_maliyet_duzelt.cjs with a fake database client.
// Run: node --test paperclip/tests/legacy_maliyet_duzelt.test.cjs
const { test } = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const { spawnSync } = require("node:child_process");
const script = require("../legacy_maliyet_duzelt.cjs");

function fakeClient(rows = {}) {
  const calls = [];
  return {
    calls,
    async query(text) {
      calls.push(text.trim());
      if (/count\(\*\)/i.test(text) && /from heartbeat_runs/i.test(text) && !/budget_reservations b/i.test(text)) {
        return { rows: rows.runs ?? [{ status: "cancelled", runs: "3", holds: "3", input_tokens: "10", output_tokens: "2" }] };
      }
      if (/budget_reservations b/i.test(text) && /^select/i.test(text.trim())) {
        return { rows: rows.orphans ?? [{ state: "settled", holds: "1" }] };
      }
      if (/^update heartbeat_runs/i.test(text.trim())) return { rowCount: 3 };
      if (/^update budget_reservations/i.test(text.trim())) return { rowCount: 1 };
      return { rows: [] };
    },
  };
}

const writes = (calls) => calls.filter((sql) => /^(update|insert|delete)/i.test(sql));

test("default run only reads, inside a read-only transaction", async () => {
  const client = fakeClient();
  const lines = [];
  await script.run({ client, apply: false, boundMinutes: 10, log: (l) => lines.push(l) });
  assert.match(client.calls[0], /^begin transaction read only$/i);
  assert.equal(client.calls.at(-1), "rollback");
  assert.deepEqual(writes(client.calls), []);
  assert.ok(lines.some((l) => l.includes("Yalnız okuma")), lines.join("\n"));
  assert.ok(lines.some((l) => l.includes("--uygula")), "dry run names the option that writes");
});

test("--uygula marks the runs and closes orphan holds in one transaction", async () => {
  const client = fakeClient();
  const lines = [];
  const result = await script.run({ client, apply: true, boundMinutes: 10, log: (l) => lines.push(l) });
  assert.equal(client.calls[0], "begin");
  assert.equal(client.calls.at(-1), "commit");
  assert.equal(writes(client.calls).length, 2);
  assert.deepEqual(result, { markedRuns: 3, closedHolds: 1 });
});

test("a failed write rolls the whole transaction back", async () => {
  const client = fakeClient();
  const original = client.query.bind(client);
  client.query = async (text) => {
    if (/^update budget_reservations/i.test(text.trim())) { client.calls.push(text.trim()); throw new Error("boom"); }
    return original(text);
  };
  await assert.rejects(script.run({ client, apply: true, boundMinutes: 10, log: () => {} }), /boom/);
  assert.equal(client.calls.at(-1), "rollback");
  assert.ok(!client.calls.includes("commit"));
});

test("the mark only selects terminal legacy runs past the bound whose receipt is not ready", () => {
  const sql = script.markLegacyRunsSql({ boundMinutes: 10 });
  assert.match(sql, /runtime_mode = 'legacy'/);
  assert.match(sql, /status in \('succeeded', 'failed', 'cancelled', 'timed_out', 'interrupted'\)/);
  assert.match(sql, /cost_accounting_pending/);
  assert.match(sql, /cost_accounted_at is null/);
  assert.match(sql, /'accountingReceiptReady' = 'false'/);
  assert.match(sql, /'accountingCaptureFailed' is distinct from 'true'/);
  assert.match(sql, /interval '10 minutes'/);
  assert.match(sql, /"accountingCaptureFailed":true/);
  assert.match(sql, /"issue":"AJA-6344"/);
  assert.doesNotMatch(sql, /updated_at\s*=/, "the bound reads updated_at; the mark must not move it");
});

test("orphan holds are only those of terminal runs that are already settled", () => {
  const sql = script.closeOrphanHoldsSql();
  assert.match(sql, /b\.state = 'held'/);
  assert.match(sql, /r\.cost_accounting_pending = false or r\.cost_accounted_at is not null/);
  assert.match(sql, /r\.status in \('succeeded', 'failed', 'cancelled', 'timed_out', 'interrupted'\)/);
});

test("the bound must be a whole number of at least 10 minutes", () => {
  assert.throws(() => script.markLegacyRunsSql({ boundMinutes: 5 }), /10/);
  assert.throws(() => script.markLegacyRunsSql({ boundMinutes: "10; drop table x" }), /10/);
  assert.deepEqual(script.parseArgs(["--uygula", "--bekleme-dk", "30"]), { apply: true, boundMinutes: 30 });
  assert.deepEqual(script.parseArgs([]), { apply: false, boundMinutes: 10 });
  assert.throws(() => script.parseArgs(["--apply"]), /--apply/);
});

test("command line rejects unknown options before touching the database", () => {
  const result = spawnSync(process.execPath, [path.join(__dirname, "..", "legacy_maliyet_duzelt.cjs"), "--hepsini-sil"],
    { encoding: "utf8", env: { PATH: process.env.PATH } });
  assert.equal(result.status, 2);
  assert.match(result.stderr, /--hepsini-sil/);
});
