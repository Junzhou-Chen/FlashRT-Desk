"""Control a running FlashRT Desk workbench from a terminal."""

import argparse
import base64
import json
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--port", type=int, default=7810, help="Workbench loopback port")
    commands = cli.add_subparsers(dest="command", required=True)
    for name in ("models", "devices", "runs"):
        commands.add_parser(name, help=f"List {name} and their IDs")
    device = commands.add_parser(
        "add-device", help="Register an interpreter and print its device ID"
    )
    device.add_argument("name")
    device.add_argument(
        "--python", required=True, help="Interpreter on the target device"
    )
    device.add_argument(
        "--host", help="SSH alias or user@host (omit for a local interpreter)"
    )
    device.add_argument("--jump-host", help="SSH gateway alias or user@host")
    probe = commands.add_parser(
        "probe", help="Print the target interpreter's device and package information"
    )
    probe.add_argument("device")
    model = commands.add_parser(
        "import-model",
        help="Register weights using a built-in preset and print the new model ID",
    )
    model.add_argument("name")
    model.add_argument("--preset", required=True)
    model.add_argument(
        "--source", required=True, help="Model ID or directory on the target device"
    )
    deploy = commands.add_parser(
        "deploy", help="Start a worker, wait until ready and print its deployment ID"
    )
    deploy.add_argument("model")
    deploy.add_argument("--device", required=True, help="ID from devices")
    deploy.add_argument("--target", default="auto", help="auto, cuda, rocm, mps or cpu")
    deploy.add_argument("--source", help="Override the model ID or weights directory")
    deploy.add_argument(
        "--offline",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Use only weights available on the device",
    )
    deploy.add_argument(
        "--wait",
        type=int,
        default=600,
        metavar="SECONDS",
        help="Time to wait for loading (0 returns the ID immediately)",
    )
    for name, help_text in (
        ("status", "Show worker status and logs"),
        ("stop", "Stop the worker"),
    ):
        commands.add_parser(name, help=help_text).add_argument("id")
    ask = commands.add_parser(
        "ask", help="Send one request and print the answer or saved media path"
    )
    ask.add_argument("id", help="Deployment ID")
    ask.add_argument("--text", default="")
    ask.add_argument("--image", type=Path, help="Input image on this computer")
    ask.add_argument(
        "--limit", type=int, default=96, help="Maximum generated tokens (1–512)"
    )
    ask.add_argument("--output", type=Path, help="Save the result to a new file")
    return cli


def call(port, path, payload=None):
    body = None if payload is None else json.dumps(payload).encode()
    request = Request(
        f"http://127.0.0.1:{port}/api/{path}",
        data=body,
        headers={"Content-Type": "application/json", "X-Desk-Client": "1"},
    )
    try:
        with urlopen(request, timeout=330) as response:
            return json.load(response)
    except HTTPError as exc:
        with exc:
            raise ValueError(json.load(exc)["error"]) from exc
    except URLError as exc:
        raise ValueError(
            f"Cannot reach the workbench on port {port}. Start python3 -m flashrt_desk --no-browser or check --port."
        ) from exc


def deploy(args):
    if args.wait < 0:
        raise ValueError("--wait must be zero or positive.")
    state = call(args.port, "state")
    device = next((d for d in state["devices"] if d["id"] == args.device), None)
    if device is None:
        raise ValueError("Unknown device ID. Use devices to list registered devices.")
    saved = device["weight_paths"].get(args.model)
    last = next(
        (
            j
            for j in state["jobs"]
            if j["device"] == args.device and j["model"] == args.model and j["actual"]
        ),
        {},
    )
    source = args.source or saved or last.get("source", "")
    offline = args.offline
    if offline is None:
        offline = False if args.source else bool(saved or last.get("offline"))
    job = call(
        args.port,
        "deployments",
        dict(
            model=args.model,
            device=args.device,
            source=source,
            offline=offline,
            target=args.target,
        ),
    )
    key = job["id"]
    print(f"Deployment {key} on {device['name']}", file=sys.stderr, flush=True)
    deadline = time.monotonic() + args.wait
    while args.wait and job["status"] == "starting":
        if time.monotonic() >= deadline:
            raise ValueError(
                f"Still loading. Use status {key} to inspect or stop {key} to cancel."
            )
        time.sleep(0.25)
        job = call(args.port, f"deployments/{key}")
    if job["status"] in ("failed", "stopped"):
        raise ValueError(job["error"] or f"Deployment {key} {job['status']}.")
    print(key)


def ask(args):
    if args.output and args.output.exists():
        raise ValueError(f"Output file already exists: {args.output}")
    payload = dict(text=args.text, limit=args.limit)
    if args.image:
        if args.image.stat().st_size > 6 * 1024 * 1024:
            raise ValueError("Select an input image of at most 6 MiB.")
        payload["image"] = base64.b64encode(args.image.read_bytes()).decode("ascii")
    reply = call(args.port, f"deployments/{args.id}/infer", payload)
    out = reply["output"]
    print(f"{reply['elapsed_ms']} ms", file=sys.stderr)
    if "animation" in out or "image" in out:
        field, extension = ("image", "png") if "image" in out else ("animation", "webp")
        destination = args.output or Path(f"{args.id}-{uuid4().hex[:8]}.{extension}")
        contents = base64.b64decode(out[field], validate=True)
    else:
        answer = out["text"] if "text" in out else json.dumps(out["labels"], indent=2)
        if not args.output:
            print(answer)
            return
        destination, contents = args.output, (answer + "\n").encode()
    with destination.open("xb") as result:
        result.write(contents)
    print(destination)


def main():
    args = parser().parse_args()
    command = args.command
    try:
        if command in ("models", "devices", "runs"):
            state = call(args.port, "state")
            fields = {
                "models": ("id", "name", "kind"),
                "devices": ("id", "name", "kind", "python"),
                "runs": ("id", "model", "device", "status", "actual"),
            }[command]
            print("\t".join(f.upper() for f in fields))
            for row in state["jobs" if command == "runs" else command]:
                print("\t".join(str(row[f] or "—") for f in fields))
        elif command == "add-device":
            if args.jump_host and not args.host:
                raise ValueError("--jump-host needs an SSH target in --host.")
            result = call(
                args.port,
                "devices",
                dict(
                    name=args.name,
                    kind="ssh" if args.host else "local",
                    python=args.python,
                    host=args.host or "",
                    jump_host=args.jump_host or "",
                ),
            )
            print(result["id"])
        elif command == "probe":
            info = call(args.port, f"devices/{args.device}/probe", {})["info"]
            if "error" in info:
                raise ValueError(info["error"])
            print(json.dumps(info, indent=2))
        elif command == "import-model":
            models = call(args.port, "state")["models"]
            preset = next((m for m in models if m["id"] == args.preset), None)
            if preset is None:
                raise ValueError(
                    "Unknown preset. Use models to find a built-in model ID."
                )
            print(
                call(
                    args.port,
                    "models",
                    dict(
                        name=args.name,
                        source=args.source,
                        adapter=preset["adapter"],
                        preset=args.preset,
                    ),
                )["id"]
            )
        elif command == "deploy":
            deploy(args)
        elif command == "ask":
            ask(args)
        elif command == "status":
            job = call(args.port, f"deployments/{args.id}")
            print(job["status"], job["actual"], job["error"])
            for entry in job["logs"]:
                print(entry["line"])
        elif command == "stop":
            print(call(args.port, f"deployments/{args.id}/stop", {})["status"])
    except (OSError, ValueError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
