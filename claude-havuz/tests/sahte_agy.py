#!/usr/bin/env python3
"""Offline fixture for the Gemini CLI contract."""
import json
import os
import stat
import sys
import time

args = sys.argv[1:]
if args == ["acp"]:
    with open(os.environ["FAKE_AGY_RECORD"], "a") as record:
        record.write(json.dumps({"home": os.environ["HOME"]}) + "\n")
    sys.exit(0)
if args[args.index("--input-format") + 1] != "stream-json":
    sys.exit("fixture expects stream-json input")
message = json.load(sys.stdin)
assert message["event"] == "user"
data = {"args": args, "cwd": os.getcwd(), "home": os.environ["HOME"], "stdin": message["message"]["content"]}
if "--settings" in args:
    settings = args[args.index("--settings") + 1]
    with open(settings) as file:
        config = json.load(file)
        data["mcp_names"] = list(config.get("mcpServers", {}))
        data["tool_permission"] = config.get("toolPermission")
    data.update(settings_path=settings, settings_mode=stat.S_IMODE(os.stat(settings).st_mode))
with open(os.environ["FAKE_AGY_RECORD"], "a") as record:
    record.write(json.dumps(data) + "\n")
time.sleep(float(os.environ.get("FAKE_AGY_SLEEP", "0")))
scenario = os.environ.get("FAKE_AGY_SCENARIO", "success")
if os.environ.get("FAKE_AGY_QUOTA_HOME") == os.environ["HOME"]:
    scenario = "quota"
if scenario == "startup-error":
    print("Error: fixture startup failed", file=sys.stderr)
    sys.exit(2)
session = "12345678-1234-4234-8234-123456789abc"
print(json.dumps({"event": "init", "conversation_id": session, "init": {"cwd": os.getcwd()}}))
if scenario == "quota":
    print("Individual quota reached. Resets in 0h10m0s", file=sys.stderr)
elif scenario == "quota_unknown":
    print("Individual quota reached.", file=sys.stderr)
elif scenario == "error":
    print(json.dumps({"event": "result", "result": {"status": "ERROR", "error": "fixture failure"}}))
else:
    print(json.dumps({"event": "step_update", "step_update": {
        "step_type": "agent_response", "state": "DONE", "text_delta": "fixture answer",
    }}))
    if scenario == "response-then-hang":
        sys.stdout.flush()
        time.sleep(30)
    print(json.dumps({"event": "step_update", "step_update": {
        "step_type": "tool", "state": "DONE", "step_index": 4,
        "tool_info": {"name": "fixture", "parameters": {}, "output": "fixture output"},
    }}))
    print(json.dumps({"event": "result", "result": {
        "conversation_id": session, "status": "SUCCESS", "response": "fixture answer",
        "usage": {"input_tokens": 7, "output_tokens": 3, "cache_read_tokens": 2},
    }}))
