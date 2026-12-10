#!/usr/bin/env python3
"""Controller-side half of the remote worker adapter.

An agent that runs on the controller (this machine) works inside a verifier
campaign that lives on a GPU device reached over SSH. Every action goes through
this command, and the device-side shim brackets it with the verifier's hooks,
so the campaign ledger is written by the harness and not by the worker.

Worker commands
    hx run   [--timeout S] [--desc TEXT] [--detach [--log PATH]] -- COMMAND
    hx put   LOCAL_FILE REMOTE_PATH [--exec]
    hx get   REMOTE_PATH [LOCAL_FILE]
    hx pull  REMOTE_DIR LOCAL_DIR
    hx push  LOCAL_DIR REMOTE_DIR

Driver commands
    hx session [--source startup|resume|compact] [--new]
    hx stop    [--active]
    hx install

Relative remote paths are resolved inside the campaign. Configuration is read
from the JSON file named by HX_CONFIG (default: ./hx.local.json):

    {"host": "user@device", "workspace": "/abs/campaign", "verifier": "/abs/venv/bin/inference-verifier",
     "python": "/abs/venv/bin/python", "shim": "/abs/bin/hx_remote.py",
     "readable": ["/abs/shared-assets"], "ssh_options": []}

Standard library only.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXCLUDES = (".git/", "__pycache__/", "*.pyc", "build/", "*.so", "*.o", "*.safetensors", "*.bin", "*.pt")


def load_config() -> tuple[dict, Path]:
    path = Path(os.environ.get("HX_CONFIG") or "hx.local.json").expanduser().resolve()
    if not path.is_file():
        sys.exit(f"hx: configuration not found: {path} (set HX_CONFIG)")
    return json.loads(path.read_text(encoding="utf-8")), path


def ssh_base(config: dict) -> list[str]:
    return [
        "ssh", "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
        "-o", "ControlMaster=auto", "-o", "ControlPath=~/.ssh/hx-%C", "-o", "ControlPersist=600",
        "-o", "ServerAliveInterval=30", "-o", "ConnectTimeout=20",
        *config.get("ssh_options", []), config["host"],
    ]


def session_path(config_path: Path) -> Path:
    return config_path.with_suffix(".session")


def current_session(config_path: Path) -> str:
    path = session_path(config_path)
    if not path.is_file():
        path.write_text(f"hx-{uuid.uuid4().hex[:12]}\n", encoding="utf-8")
    return path.read_text(encoding="utf-8").strip()


def call(config: dict, config_path: Path, request: dict, timeout: float | None = None) -> dict:
    request = {
        "workspace": config["workspace"], "verifier": config["verifier"],
        "session": current_session(config_path), "readable": config.get("readable", []),
        "agent_type": config.get("agent_type", "remote-worker"), **request,
    }
    command = ssh_base(config) + [f"{config['python']} {config['shim']}"]
    try:
        done = subprocess.run(command, input=json.dumps(request), capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"error": "the SSH call did not return in time; the remote command may still be running"}
    if not done.stdout.strip():
        return {"error": f"no reply from the device (ssh exit {done.returncode}): {done.stderr.strip()[-600:]}"}
    try:
        return json.loads(done.stdout.strip().splitlines()[-1])
    except json.JSONDecodeError:
        return {"error": "unreadable reply from the device", "raw": done.stdout[-600:]}


def show_mirrors(reply: dict) -> None:
    for text in reply.get("mirrors") or []:
        print(f"\n[verifier] {text}")


def finish(reply: dict) -> int:
    if reply.get("error"):
        print(f"hx: {reply['error']}", file=sys.stderr)
        return 2
    if reply.get("refused"):
        print(f"hx: refused: {reply['reason']}", file=sys.stderr)
        return 3
    return 0


def cmd_run(config: dict, config_path: Path, args: argparse.Namespace) -> int:
    command = " ".join(args.command).strip()
    if not command:
        sys.exit("hx run: give a command after --")
    reply = call(config, config_path, {
        "op": "run", "command": command, "description": args.desc or "",
        "timeout": args.timeout, "detach": args.detach, "log": args.log,
    }, timeout=None if args.detach else args.timeout + 60)
    code = finish(reply)
    if code:
        return code
    if reply.get("detached"):
        print(f"[hx] detached pid={reply['pid']} log={reply['log']} exit_file={reply['exit_file']} action={reply['action']}")
        show_mirrors(reply)
        return 0
    note = " TIMED OUT" if reply.get("timed_out") else ""
    print(f"[hx] exit={reply['exit_code']}{note} seconds={reply['seconds']} action={reply['action']}"
          + (f" (output truncated; full copy at {reply['full_output']})" if reply.get("truncated") else ""))
    if reply.get("stdout"):
        print(reply["stdout"].rstrip("\n"))
    if reply.get("stderr"):
        print("--- stderr ---")
        print(reply["stderr"].rstrip("\n"))
    show_mirrors(reply)
    return 0 if reply["exit_code"] == 0 and not reply.get("timed_out") else 1


def cmd_put(config: dict, config_path: Path, args: argparse.Namespace) -> int:
    data = Path(args.local).read_bytes()
    reply = call(config, config_path, {
        "op": "put", "path": args.remote, "executable": args.exec,
        "content_b64": base64.b64encode(data).decode(),
    }, timeout=300)
    code = finish(reply)
    if code:
        return code
    print(f"[hx] {'created' if reply['created'] else 'updated'} {reply['path']} ({reply['bytes']} bytes) action={reply['action']}")
    show_mirrors(reply)
    return 0


def cmd_get(config: dict, config_path: Path, args: argparse.Namespace) -> int:
    reply = call(config, config_path, {"op": "get", "path": args.remote}, timeout=300)
    code = finish(reply)
    if code:
        return code
    data = base64.b64decode(reply["content_b64"])
    if args.local:
        target = Path(args.local)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        print(f"[hx] saved {reply['path']} to {target} ({len(data)} bytes)" + (" TRUNCATED" if reply["truncated"] else ""))
    else:
        sys.stdout.write(data.decode("utf-8", errors="replace"))
    return 0


def remote_path(config: dict, name: str) -> str:
    return name if name.startswith("/") else f"{config['workspace'].rstrip('/')}/{name}"


def rsync(config: dict, source: str, target: str, extra: list[str]) -> subprocess.CompletedProcess:
    shell = " ".join(ssh_base(config)[:-1])
    excludes = [item for pattern in EXCLUDES for item in ("--exclude", pattern)]
    return subprocess.run(["rsync", "-rlpt", "--itemize-changes", "-e", shell, *excludes, *extra, source, target],
                          capture_output=True, text=True)


def cmd_pull(config: dict, config_path: Path, args: argparse.Namespace) -> int:
    local = Path(args.local)
    local.mkdir(parents=True, exist_ok=True)
    done = rsync(config, f"{config['host']}:{remote_path(config, args.remote).rstrip('/')}/", f"{local}/", [])
    if done.returncode:
        print(done.stderr.strip()[-800:], file=sys.stderr)
        return 2
    count = sum(1 for line in done.stdout.splitlines() if line.startswith(">f"))
    print(f"[hx] pulled {count} file(s) from {args.remote} into {local}")
    return 0


def cmd_push(config: dict, config_path: Path, args: argparse.Namespace) -> int:
    remote = remote_path(config, args.remote).rstrip("/")
    if not (remote + "/").startswith(config["workspace"].rstrip("/") + "/"):
        print("hx: refused: uploads must stay inside the campaign", file=sys.stderr)
        return 3
    done = rsync(config, f"{Path(args.local)}/", f"{config['host']}:{remote}/", [])
    if done.returncode:
        print(done.stderr.strip()[-800:], file=sys.stderr)
        return 2
    changed = [line.split(maxsplit=1)[1] for line in done.stdout.splitlines() if line.startswith("<f")]
    relative = remote[len(config["workspace"].rstrip("/")) + 1:]
    if changed:
        call(config, config_path, {"op": "note_writes", "paths": [f"{relative}/{name}" for name in changed]}, timeout=600)
    print(f"[hx] pushed {len(changed)} changed file(s) to {args.remote}")
    for name in changed[:40]:
        print(f"  {name}")
    return 0


def cmd_session(config: dict, config_path: Path, args: argparse.Namespace) -> int:
    if args.new:
        session_path(config_path).write_text(f"hx-{uuid.uuid4().hex[:12]}\n", encoding="utf-8")
    reply = call(config, config_path, {"op": "session", "source": args.source}, timeout=300)
    code = finish(reply)
    if code:
        return code
    print(json.dumps(reply, ensure_ascii=False, indent=2))
    return 0


def cmd_stop(config: dict, config_path: Path, args: argparse.Namespace) -> int:
    reply = call(config, config_path, {"op": "stop", "stop_hook_active": args.active}, timeout=600)
    code = finish(reply)
    if code:
        return code
    print(json.dumps(reply, ensure_ascii=False, indent=2))
    return 0 if reply["decision"] == "allow" else 10


def cmd_install(config: dict, config_path: Path, args: argparse.Namespace) -> int:
    shim = config["shim"]
    prepare = subprocess.run(ssh_base(config) + [f"mkdir -p {os.path.dirname(shim)} && cat > {shim}"],
                             input=(HERE / "hx_remote.py").read_text(encoding="utf-8"), capture_output=True, text=True)
    if prepare.returncode:
        print(prepare.stderr.strip()[-600:], file=sys.stderr)
        return 2
    print(f"[hx] installed {shim} on {config['host']}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="hx", description="Work inside a remote verifier campaign.")
    sub = parser.add_subparsers(dest="name", required=True)
    run = sub.add_parser("run")
    run.add_argument("--timeout", type=float, default=540)
    run.add_argument("--desc")
    run.add_argument("--detach", action="store_true")
    run.add_argument("--log")
    run.add_argument("command", nargs=argparse.REMAINDER)
    put = sub.add_parser("put")
    put.add_argument("local")
    put.add_argument("remote")
    put.add_argument("--exec", action="store_true")
    get = sub.add_parser("get")
    get.add_argument("remote")
    get.add_argument("local", nargs="?")
    pull = sub.add_parser("pull")
    pull.add_argument("remote")
    pull.add_argument("local")
    push = sub.add_parser("push")
    push.add_argument("local")
    push.add_argument("remote")
    session = sub.add_parser("session")
    session.add_argument("--source", default="startup", choices=("startup", "resume", "compact", "clear"))
    session.add_argument("--new", action="store_true")
    stop = sub.add_parser("stop")
    stop.add_argument("--active", action="store_true")
    sub.add_parser("install")
    args = parser.parse_args()
    if args.name == "run" and args.command[:1] == ["--"]:
        args.command = args.command[1:]
    config, config_path = load_config()
    handler = {"run": cmd_run, "put": cmd_put, "get": cmd_get, "pull": cmd_pull, "push": cmd_push,
               "session": cmd_session, "stop": cmd_stop, "install": cmd_install}[args.name]
    return handler(config, config_path, args)


if __name__ == "__main__":
    raise SystemExit(main())
