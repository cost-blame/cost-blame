"""Asks Codex which tools and skills it found, without needing an account."""
import json
import os
import subprocess
import sys

process = subprocess.Popen(["codex", "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                           text=True)


def ask(request_id, method, parameters):
    process.stdin.write(json.dumps({"id": request_id, "method": method, "params": parameters}) + "\n")
    process.stdin.flush()
    for line in process.stdout:
        message = json.loads(line)
        if message.get("id") == request_id:
            return message.get("result") or sys.exit(f"{method} failed: {message}")
    sys.exit(f"Codex stopped before it answered {method}")


ask(1, "initialize", {"clientInfo": {"name": "cost-blame-test", "version": "1"}})
process.stdin.write(json.dumps({"method": "initialized"}) + "\n")
servers = {server["name"]: server for server in ask(2, "mcpServerStatus/list", {})["data"]}
skills = json.dumps(ask(3, "skills/list", {"cwds": [os.getcwd()]}))
process.terminate()

print("servers:", {name: sorted(server["tools"]) for name, server in servers.items()})
assert sorted(servers["cost-blame"]["tools"]) == ["commits", "compare", "measure", "read_profile", "set_machine"]
assert "make-code-faster" in skills, skills
print("Codex found the tools and the skill")
