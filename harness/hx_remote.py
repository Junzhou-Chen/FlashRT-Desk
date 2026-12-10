#!/usr/bin/env python3
"""Device-side half of the remote worker adapter.

Reads one JSON request on stdin, performs it inside a verifier campaign and
prints one JSON reply. Every worker action is bracketed by the verifier's
``behavior-hook`` so the campaign ledger records it without relying on the
worker to report its own actions. The driver operations (``session`` and
``stop``) call the verifier's ``session-hook`` and ``stop-hook``.

The file is standard library only and is shipped to the device unchanged.
"""

from __future__ import annotations

import base64
import json
import os
import re
import signal
import subprocess
import sys
import time
import uuid
from pathlib import Path

OUTPUT_LIMIT = 24_000  # characters of stdout returned to the worker
ERROR_LIMIT = 8_000
HOOK_EXCERPT = 6_000  # characters of output handed to the verifier hook

# Actions an unattended worker must not take on a shared machine. The guard is
# deliberately narrow: it stops the few mistakes that would hurt other users or
# leave the campaign boundary, and it reports the refusal instead of guessing.
DENY = (
    (r"(^|[\s;&|(])sudo\b", "sudo is not available to the worker"),
    (r"(^|[\s;&|(])(shutdown|reboot|halt|poweroff)\b", "power control is not available to the worker"),
    (r"(^|[\s;&|(])(pkill|killall)\b", "kill by name can hit other users' jobs; use the PID you started"),
    (r"nvidia-smi\b[^\n;|&]*(--gpu-reset|\s-r\b)", "GPU reset affects other users"),
    (r"(^|[\s;&|(])git\s+push\b", "pushing is the driver's decision"),
    (r"(^|[\s;&|(])(curl|wget|aria2c)\b", "downloads need the driver's approval"),
    (r"(huggingface-cli|hf)\s+download\b|snapshot_download\s*\(|hf_hub_download\s*\(",
     "model and dataset downloads need the driver's approval"),
    (r"(^|[\s;&|(])(mkfs|fdisk|parted)\b|\bdd\s+if=", "disk tools are not available to the worker"),
)


def fail(message: str, code: int = 2) -> None:
    print(json.dumps({"error": message}, ensure_ascii=False))
    sys.exit(code)


def inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def clip(text: str, limit: int) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    half = limit // 2
    return text[:half] + "\n...[truncated]...\n" + text[-half:], True


class Campaign:
    def __init__(self, request: dict) -> None:
        self.root = Path(request["workspace"]).resolve()
        if not (self.root / "verifier-config.json").is_file():
            fail(f"not a verifier campaign: {self.root}")
        self.verifier = request["verifier"]
        self.session = str(request.get("session") or "no-session")
        self.agent = request.get("agent_type") or "remote-worker"
        self.writable = [self.root] + [Path(p).resolve() for p in request.get("writable", [])]
        self.readable = self.writable + [Path(p).resolve() for p in request.get("readable", [])]

    def hook(self, name: str, payload: dict, extra: tuple[str, ...] = ()) -> dict:
        try:
            done = subprocess.run(
                [self.verifier, name, "--workspace", str(self.root), *extra],
                input=json.dumps(payload), capture_output=True, text=True, timeout=180,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            return {"hook_error": f"{name}: {error}"}
        text = done.stdout.strip()
        if done.returncode != 0 and not text:
            return {"hook_error": f"{name} exited {done.returncode}: {done.stderr.strip()[-400:]}"}
        try:
            value = json.loads(text) if text else {}
        except json.JSONDecodeError:
            return {"hook_error": f"{name} printed non-JSON output", "raw": text[-400:]}
        return value if isinstance(value, dict) else {"raw": value}

    def tool(self, phase: str, action: str, tool: str, tool_input: dict, response: str | None = None) -> str | None:
        payload = {
            "hook_event_name": phase,
            "session_id": self.session,
            "agent_type": self.agent,
            "tool_name": tool,
            "tool_input": tool_input,
            "tool_use_id": action,
        }
        if response is not None:
            payload["tool_response"] = response
        reply = self.hook("behavior-hook", payload)
        return (reply.get("hookSpecificOutput") or {}).get("additionalContext") or reply.get("hook_error")

    def environment(self) -> dict:
        env = dict(os.environ)
        env["PATH"] = f"{Path(self.verifier).parent}:{env.get('PATH', '')}"
        env["HX_SESSION_ID"] = self.session
        # The verifier's hook-gap check keys on this variable: `record` exits 3
        # when the calling session left no event in the ledger.
        env["CLAUDE_CODE_SESSION_ID"] = self.session
        env["HX_WORKSPACE"] = str(self.root)
        return env


def op_run(campaign: Campaign, request: dict) -> dict:
    command = str(request["command"])
    for pattern, reason in DENY:
        if re.search(pattern, command):
            return {"refused": True, "reason": f"blocked by the adapter: {reason}"}
    action = f"hx_{uuid.uuid4().hex[:12]}"
    tool_input = {"command": command, "description": str(request.get("description") or "")}
    mirrors = [campaign.tool("PreToolUse", action, "Bash", tool_input)]
    logs = campaign.root / "logs" / "hx"
    logs.mkdir(parents=True, exist_ok=True)
    started = time.time()

    if request.get("detach"):
        log = campaign.root / str(request.get("log") or f"logs/hx/{action}.log")
        if not inside(log, campaign.root):
            return {"refused": True, "reason": "the log path must stay inside the campaign"}
        log.parent.mkdir(parents=True, exist_ok=True)
        wrapped = f"({command}) > {json.dumps(str(log))} 2>&1; echo $? > {json.dumps(str(log) + '.exit')}"
        child = subprocess.Popen(
            ["bash", "-c", wrapped], cwd=campaign.root, env=campaign.environment(),
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        summary = f"detached pid={child.pid} log={log.relative_to(campaign.root)}"
        mirrors.append(campaign.tool("PostToolUse", action, "Bash", tool_input, summary))
        return {
            "action": action, "detached": True, "pid": child.pid,
            "log": str(log.relative_to(campaign.root)),
            "exit_file": str(log.relative_to(campaign.root)) + ".exit",
            "mirrors": [m for m in mirrors if m],
        }

    timeout = float(request.get("timeout") or 540)
    child = subprocess.Popen(
        ["bash", "-c", command], cwd=campaign.root, env=campaign.environment(),
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, errors="replace", start_new_session=True,
    )
    timed_out = False
    try:
        out, err = child.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        os.killpg(child.pid, signal.SIGTERM)
        try:
            out, err = child.communicate(timeout=15)
        except subprocess.TimeoutExpired:
            os.killpg(child.pid, signal.SIGKILL)
            out, err = child.communicate()
    code = child.returncode
    full = logs / f"{action}.out"
    full.write_text(f"$ {command}\n[exit {code}]\n--- stdout ---\n{out}\n--- stderr ---\n{err}\n", encoding="utf-8")
    shown_out, cut_out = clip(out, OUTPUT_LIMIT)
    shown_err, cut_err = clip(err, ERROR_LIMIT)
    excerpt = f"exit_code={code}" + (" timed_out" if timed_out else "") + f"\n{out[-HOOK_EXCERPT:]}\n{err[-HOOK_EXCERPT // 2:]}"
    phase = "PostToolUse" if code == 0 and not timed_out else "PostToolUseFailure"
    mirrors.append(campaign.tool(phase, action, "Bash", tool_input, excerpt))
    return {
        "action": action, "exit_code": code, "timed_out": timed_out,
        "seconds": round(time.time() - started, 2),
        "stdout": shown_out, "stderr": shown_err,
        "truncated": cut_out or cut_err,
        "full_output": str(full.relative_to(campaign.root)),
        "mirrors": [m for m in mirrors if m],
    }


def op_put(campaign: Campaign, request: dict) -> dict:
    target = (campaign.root / str(request["path"])).resolve() if not os.path.isabs(str(request["path"])) else Path(request["path"]).resolve()
    if not any(inside(target, root) for root in campaign.writable):
        return {"refused": True, "reason": "writes must stay inside the campaign"}
    action = f"hx_{uuid.uuid4().hex[:12]}"
    tool_input = {"file_path": str(target)}
    mirrors = [campaign.tool("PreToolUse", action, "Write", tool_input)]
    data = base64.b64decode(request["content_b64"])
    target.parent.mkdir(parents=True, exist_ok=True)
    existed = target.exists()
    target.write_bytes(data)
    if request.get("executable"):
        target.chmod(target.stat().st_mode | 0o111)
    mirrors.append(campaign.tool("PostToolUse", action, "Write", tool_input,
                                 f"{'updated' if existed else 'created'} {len(data)} bytes"))
    return {"action": action, "path": str(target), "bytes": len(data), "created": not existed,
            "mirrors": [m for m in mirrors if m]}


def op_get(campaign: Campaign, request: dict) -> dict:
    target = (campaign.root / str(request["path"])).resolve() if not os.path.isabs(str(request["path"])) else Path(request["path"]).resolve()
    if not any(inside(target, root) for root in campaign.readable):
        return {"refused": True, "reason": "reads through get are limited to the campaign and its shared assets; use run for anything else"}
    if not target.is_file():
        return {"error": f"no such file: {target}"}
    action = f"hx_{uuid.uuid4().hex[:12]}"
    tool_input = {"file_path": str(target)}
    campaign.tool("PreToolUse", action, "Read", tool_input)
    limit = int(request.get("max_bytes") or 2_000_000)
    data = target.read_bytes()
    campaign.tool("PostToolUse", action, "Read", tool_input, f"read {len(data)} bytes")
    return {"action": action, "path": str(target), "bytes": len(data), "truncated": len(data) > limit,
            "content_b64": base64.b64encode(data[:limit]).decode()}


def op_note_writes(campaign: Campaign, request: dict) -> dict:
    """Record files the worker changed through a bulk upload (rsync)."""
    recorded = 0
    for name in list(request.get("paths", []))[:400]:
        target = (campaign.root / str(name)).resolve()
        if not inside(target, campaign.root):
            continue
        action = f"hx_{uuid.uuid4().hex[:12]}"
        tool_input = {"file_path": str(target)}
        campaign.tool("PreToolUse", action, "Write", tool_input)
        campaign.tool("PostToolUse", action, "Write", tool_input, "uploaded")
        recorded += 1
    return {"recorded": recorded}


def op_session(campaign: Campaign, request: dict) -> dict:
    source = str(request.get("source") or "startup")
    reply = campaign.hook("session-hook", {
        "hook_event_name": "SessionStart", "source": source, "session_id": campaign.session,
    })
    return {"source": source, "session": campaign.session,
            "context": (reply.get("hookSpecificOutput") or {}).get("additionalContext"),
            "hook_error": reply.get("hook_error"), "raw": None if reply.get("hookSpecificOutput") else reply}


def op_stop(campaign: Campaign, request: dict) -> dict:
    reply = campaign.hook("stop-hook", {
        "hook_event_name": "Stop", "session_id": campaign.session,
        "stop_hook_active": bool(request.get("stop_hook_active")),
    })
    # Fail closed, as the upstream campaign driver does: only an explicit empty
    # reply or "allow" releases the campaign.
    if reply.get("hook_error") or "raw" in reply:
        decision = "block"
        reason = "The stop hook returned no usable decision; completion is not accepted. " + str(reply)[:400]
    elif reply.get("decision") in (None, "allow"):
        decision, reason = "allow", None
    else:
        decision, reason = "block", reply.get("reason")
    return {"decision": decision, "reason": reason, "session": campaign.session}


OPS = {"run": op_run, "put": op_put, "get": op_get, "note_writes": op_note_writes,
       "session": op_session, "stop": op_stop}


def main() -> int:
    try:
        request = json.load(sys.stdin)
    except json.JSONDecodeError as error:
        fail(f"bad request: {error}")
    op = request.get("op")
    if op not in OPS:
        fail(f"unknown operation: {op!r}")
    print(json.dumps(OPS[op](Campaign(request), request), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
