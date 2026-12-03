#!/usr/bin/env python3
"""Fake Claude CLI for pool tests. Behaviour comes from FAKE_SCENARIO."""
import json, os, signal, sys, time

rec = os.environ.get("FAKE_RECORD")
girdi = None
if os.environ.get("FAKE_READ_STDIN") == "1":
    girdi = sys.stdin.read()
if rec:
    with open(rec, "a") as fh:
        fh.write(json.dumps({
            "config_dir": os.environ.get("CLAUDE_CONFIG_DIR"),
            "stdin": girdi,
            "args": sys.argv[1:],
            "pid": os.getpid(),
            "memory_key_in_env": "MEMORY_API_KEY" in os.environ,
            "cwd": os.getcwd(),
            "disable_claude_mds": os.environ.get("CLAUDE_CODE_DISABLE_CLAUDE_MDS"),
        }) + "\n")

if sys.argv[1:2] in (["--version"], ["-v"]):
    print("9.9.9 (Claude Code)")
    sys.exit(0)

scenario = os.environ.get("FAKE_SCENARIO", "ok")
# FAKE_DOLU_HESAPLAR="02 03": the limit scenario applies only to these accounts; others succeed.
dolu_hesaplar = os.environ.get("FAKE_DOLU_HESAPLAR")
hesap = os.path.basename(os.environ.get("CLAUDE_CONFIG_DIR") or "01")
if dolu_hesaplar is not None and scenario.startswith("limit") and hesap not in dolu_hesaplar.split():
    scenario = "ok"
delay = float(os.environ.get("FAKE_SLEEP", "0"))

def emit(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()

if scenario in {"result_then_hang", "error_then_hang", "result_then_init", "result_then_waiting",
                "large_result_then_hang"}:
    emit({"type": "result", "subtype": "success", "is_error": scenario == "error_then_hang",
          "result": "x" * (2 * 1024 * 1024) if scenario == "large_result_then_hang" else "tamam"})
    if scenario == "result_then_init":
        emit({"type": "system", "subtype": "init", "session_id": "s2"})
    if scenario == "result_then_waiting":
        emit("waiting")
    time.sleep(60)
    sys.exit(0)

emit({"type": "system", "subtype": "init", "session_id": "s1" if dolu_hesaplar is None else "s-" + hesap})
dolu = os.environ.get("FAKE_DOLU_WRITE")  # "path=epoch": another run marks the account meanwhile
if dolu:
    yol, deger = dolu.rsplit("=", 1)
    with open(yol, "w") as fh:
        fh.write(deger)
rate = os.environ.get("FAKE_RATE")
if rate:
    reset = int(os.environ.get("FAKE_RATE_RESET") or time.time() + 86400)
    status = os.environ.get("FAKE_RATE_STATUS", "allowed")
    emit({"type": "rate_limit_event", "rate_limit_info": {
        "status": status, "resetsAt": reset, "rateLimitType": "seven_day",
        "unifiedWindows": {"seven_day": {"utilization": float(rate), "resetsAt": reset, "status": status}}},
        "session_id": "s1"})
if delay:
    time.sleep(delay)

if scenario in {"ok", "result_then_sigterm"}:
    emit({"type": "result", "subtype": "success", "is_error": False, "result": "tamam"})
    if scenario == "result_then_sigterm":
        os.kill(os.getpid(), signal.SIGTERM)
    sys.exit(0)
if scenario == "text_mentions_limit":
    emit({"type": "assistant", "message": {"content": [{"type": "text", "text": "Note: usage limit reached on the vendor API."}]}})
    emit({"type": "result", "subtype": "success", "is_error": False, "result": "done"})
    sys.exit(0)
if scenario.startswith("limit_synthetic:"):
    # The real CLI prints a synthetic assistant message before the limit result.
    metin = scenario[len("limit_synthetic:"):]
    emit({"type": "assistant", "message": {"model": "<synthetic>", "content": [{"type": "text", "text": metin}]}})
    emit({"type": "result", "subtype": "success", "is_error": True, "result": metin})
    sys.exit(1)
if scenario.startswith("limit_after_work:"):
    emit({"type": "assistant", "message": {"content": [{"type": "text", "text": "Dosyayi okuyorum."}]}})
    emit({"type": "result", "subtype": "success", "is_error": True, "result": scenario[len("limit_after_work:"):]})
    sys.exit(1)
if scenario.startswith("limit:"):
    emit({"type": "result", "subtype": "success", "is_error": True, "result": scenario[len("limit:"):]})
    sys.exit(1)
if scenario == "auth":
    emit({"type": "result", "subtype": "success", "is_error": True, "result": "Invalid API key · Please run /login"})
    sys.exit(1)
if scenario == "hang":
    time.sleep(60)
    sys.exit(0)
sys.exit(2)
