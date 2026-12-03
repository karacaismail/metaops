// Reads the installed Paperclip package and reports the quota-switch facts (AJA-6547).
// It only imports and reads files. It never writes into the package.
// Usage: node kurulu_kod.mjs <node_modules/@paperclipai>
import { readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";

const kok = process.argv[2];
const servis = path.join(kok, "server", "dist", "services");
const secim = await import(path.join(servis, "agent-runner-selection.js"));
const havuz = await import(path.join(servis, "ai-connection-router.js"));
const profil = await import(path.join(servis, "native-runtime", "provider-profile.js"));
const ortak = await import(path.join(kok, "adapter-utils", "dist", "index.js"));

const hedef = { driver: "local", platform: "darwin", architecture: "arm64" };
const hata = (e) => ({ hata: String(e.message), kod: e.details?.code ?? e.code ?? null });
const cevir = (adapterType, adapterConfig) => {
  try { return secim.resolveNewAgentRunner({ adapterType, adapterConfig, runner: "paperclip", target: hedef, disabledTypes: [] }); }
  catch (e) { return hata(e); }
};
const baslat = (adapterConfig) => {
  try {
    const p = profil.resolvePaperclipRunnerProviderProfile(adapterConfig);
    return profil.resolvePaperclipRunnerNativeProviderInput({ backend: p.backend, adapterConfig });
  } catch (e) { return { baslamadi: true, ...hata(e) }; }
};

// A Claude agent limited to reading. The pool then picks a Codex member for it.
const darAjan = { provider: "acpx", acpxAgent: "claude", model: "claude-opus-5-5", acpxPermissionMode: "approve-reads" };
const codexUyesi = { runtimeConfig: { provider: "codex", model: "gpt-6" } };
const once = { provider: "codex", model: "gpt-6", modelReasoningEffort: "high", codexPermissionMode: "never",
  acpxPermissionMode: "approve-all", env: { A: "1" }, cwd: "/calisma" };

function dosyalar(klasor) {
  return readdirSync(klasor).flatMap((ad) => {
    const yol = path.join(klasor, ad);
    if (statSync(yol).isDirectory()) return ad === "__tests__" || ad === "ui-dist" ? [] : dosyalar(yol);
    return ad.endsWith(".js") && !ad.endsWith(".test.js") ? [yol] : [];
  });
}
const silen = dosyalar(path.join(kok, "server", "dist"))
  .filter((yol) => /\.delete\(\s*aiConnectionTaskPins\s*\)|delete\s+from\s+"?ai_connection_task_pins/i.test(readFileSync(yol, "utf8")));

let agy;
try {
  agy = havuz.poolMemberRuntimeConfig({ id: "gemini", binding: { provider: "google", connectionId: "c", grantId: "g" },
    profile: { provider: "acpx", acpxAgent: "antigravity", model: "gemini-4-carbon-high" } }, "paperclip_runner");
} catch (e) { agy = hata(e); }

const sonuc = {
  izin_tablosu: ortak.PAPERCLIP_RUNNER_PERMISSION_CAPABILITIES,
  tam_izin: {
    codex: cevir("codex_local", { dangerouslyBypassApprovalsAndSandbox: true, model: "gpt-6" }),
    claude: cevir("claude_local", { dangerouslySkipPermissions: true }),
    opencode: cevir("opencode_local", { dangerouslySkipPermissions: true, model: "openrouter/x/y" }),
  },
  karsilanamayan: {
    codex_onay_kapali: cevir("codex_local", { dangerouslyBypassApprovalsAndSandbox: false }),
    claude_onay_kapali: cevir("claude_local", { dangerouslySkipPermissions: false }),
    codex_dosya_siniri: cevir("codex_local", { filesystemScope: "workspace" }),
    codex_ag_siniri: cevir("codex_local", { networkScope: "restricted" }),
    claude_dosya_siniri: cevir("claude_local", { filesystemScope: "workspace" }),
    codex_dar_mod: baslat({ provider: "codex", model: "gpt-6", codexPermissionMode: "on-request" }),
  },
  havuz_ayari: {
    once,
    sonra: havuz.applyAiConnectionRouterTaskSettings(once, { runtimeConfig: { provider: "acpx", acpxAgent: "claude", model: "claude-opus-5-5" } }),
  },
  dar_izin_gecisi: baslat(havuz.applyAiConnectionRouterTaskSettings(darAjan, codexUyesi)),
  hesap_bagi_silen_satir: silen.length,
  google_agy_uyesi: agy,
};
process.stdout.write("\n" + JSON.stringify(sonuc) + "\n", () => process.exit(0));
