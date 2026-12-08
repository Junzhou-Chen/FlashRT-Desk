"""Exercise registered models through a running workbench; run one worker at a time."""

import argparse
import contextlib
import base64
import hashlib
import io
import json
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from PIL import Image, ImageDraw, ImageStat


def request(base, path, payload=None):
    body = None if payload is None else json.dumps(payload).encode()
    req = Request(
        f"{base.rstrip('/')}/api/{path}",
        data=body,
        headers={"Content-Type": "application/json", "X-Desk-Client": "1"},
    )
    try:
        with urlopen(req, timeout=330) as response:
            return json.load(response)
    except HTTPError as exc:
        with exc:
            raise RuntimeError(json.load(exc)["error"]) from exc


def fixture(adapter, classification_image=None):
    if adapter == "classify" and classification_image:
        return {
            "image": base64.b64encode(classification_image.read_bytes()).decode(),
            "text": "",
        }
    if adapter in ("vision", "classify"):
        canvas = Image.new("RGB", (256, 256), "white")
        ImageDraw.Draw(canvas).ellipse((36, 36, 220, 220), fill="red")
        raw = io.BytesIO()
        canvas.save(raw, format="PNG")
        return {
            "text": "What color is the circle? Answer with just the color.",
            "image": base64.b64encode(raw.getvalue()).decode(),
            "limit": 32,
        }
    if adapter in ("diffusion", "video"):
        return {
            "text": "A red sailboat on a calm blue lake, green mountains in the distance, bright daylight."
        }
    if adapter == "search":
        return {"text": "How do I connect to a remote device?"}
    return {"text": "What is two plus three? Reply with the number only.", "limit": 32}


def verify(model, output, media, expected_label=None):
    adapter = model["adapter"]
    if adapter in ("search", "chat", "vision"):
        reply = output["text"].strip()
        pattern = {"chat": r"\b(5|five)\b", "vision": r"\bred\b", "search": r"\bSSH\b"}[
            adapter
        ]
        if not re.search(pattern, reply, re.I):
            raise ValueError(f"Unexpected answer: {reply}")
        return {"answer": reply}
    if adapter == "classify":
        labels = output["labels"]
        if not labels or not all(0 <= x["score"] <= 1 and x["name"] for x in labels):
            raise ValueError("Invalid classification scores")
        if expected_label and not any(
            expected_label.casefold() in label["name"].casefold() for label in labels
        ):
            raise ValueError(
                f"Expected a top label containing {expected_label!r}: {labels}"
            )
        return {"labels": labels}
    video = adapter == "video"
    raw = base64.b64decode(output["animation" if video else "image"], validate=True)
    with Image.open(io.BytesIO(raw)) as im:
        settings = model["generation"]
        count = getattr(im, "n_frames", 1)
        if im.size != (settings["width"], settings["height"]) or count != settings.get(
            "frames", 1
        ):
            raise ValueError(f"Unexpected media geometry: {im.size}, {count} frames")
        frame_hashes = set()
        for frame in range(count):
            im.seek(frame)
            rgb = im.convert("RGB")
            if max(ImageStat.Stat(rgb).stddev) < 2:
                raise ValueError("Near-constant frame")
            frame_hashes.add(hashlib.sha256(rgb.tobytes()).digest())
        if video and (len(frame_hashes) < 2 or output["fps"] != settings["fps"]):
            raise ValueError("Invalid animation")
        shape = {
            "width": im.width,
            "height": im.height,
            "frames": count,
            "distinct_frames": len(frame_hashes),
        }
    if media:
        media.mkdir(parents=True, exist_ok=True)
        (media / (model["id"] + (".webp" if video else ".png"))).write_bytes(raw)
    return dict(shape, sha256=hashlib.sha256(raw).hexdigest())


def exercise(args, model, source):
    start = time.monotonic()
    job_id = request(
        args.url,
        "deployments",
        {
            "model": model["id"],
            "device": args.device,
            "source": source,
            "offline": args.offline,
            "target": args.target,
        },
    )["id"]
    prefix = f"deployments/{job_id}"
    try:
        while time.monotonic() - start < args.load_timeout:
            job = request(args.url, prefix)
            if job["status"] == "ready":
                break
            if job["status"] != "starting":
                raise RuntimeError(job["error"] or job["status"])
            time.sleep(1)
        else:
            raise TimeoutError("Model load timed out")
        load_s = round(time.monotonic() - start, 2)
        reply = request(
            args.url,
            prefix + "/infer",
            fixture(model["adapter"], args.classification_image),
        )
        output = verify(model, reply["output"], args.media, args.expected_label)
        return {
            "model": model["id"],
            "passed": True,
            "backend": job["actual"],
            "load_s": load_s,
            "request_ms": reply["elapsed_ms"],
            **output,
        }
    finally:
        request(args.url, prefix + "/stop", {})


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("models", nargs="+", help="Catalog or custom model IDs")
    cli.add_argument("--device", default="local")
    cli.add_argument(
        "--standalone",
        action="store_true",
        help="Launch a temporary workbench on this host",
    )
    cli.add_argument("--url", default="http://127.0.0.1:7810")
    cli.add_argument(
        "--source-map",
        type=Path,
        help="JSON object mapping model IDs to paths on the device",
    )
    cli.add_argument("--offline", action="store_true")
    cli.add_argument(
        "--target", default="auto", choices=["auto", "cuda", "rocm", "mps", "cpu"]
    )
    cli.add_argument("--load-timeout", type=int, default=300)
    cli.add_argument("--results", type=Path, help="Append one JSON record per model")
    cli.add_argument(
        "--media", type=Path, help="Save decoded image and animation files here"
    )
    cli.add_argument(
        "--classification-image", type=Path, help="Use this image for classification"
    )
    cli.add_argument(
        "--expected-label",
        help="Require a top classification label containing this text",
    )
    args = cli.parse_args()
    if args.expected_label and not args.classification_image:
        cli.error("Supply --classification-image when checking an expected label")
    if args.standalone and args.device != "local":
        cli.error("Standalone mode tests this host. Omit --device or select local.")
    with contextlib.ExitStack() as resources:
        if args.standalone:
            directory = resources.enter_context(
                tempfile.TemporaryDirectory(prefix="flashrt-desk-smoke-")
            )
            command = [
                sys.executable,
                "-m",
                "flashrt_desk",
                "--no-browser",
                "--port",
                "0",
                "--data",
                directory,
            ]
            server = subprocess.Popen(command, stdout=subprocess.PIPE, text=True)
            resources.callback(server.wait)
            resources.callback(server.terminate)
            resources.callback(server.stdout.close)
            args.url = server.stdout.readline().strip()
            if not args.url.startswith("http://127.0.0.1:"):
                cli.error("The temporary workbench did not start")
        return run_models(cli, args)


def run_models(cli, args):
    catalog = {item["id"]: item for item in request(args.url, "state")["models"]}
    if set(args.models) - catalog.keys():
        cli.error("Unknown model ID")
    sources = json.loads(args.source_map.read_text()) if args.source_map else {}
    passed = True
    for key in args.models:
        print("Starting", key, flush=True)
        try:
            row = exercise(args, catalog[key], sources.get(key, catalog[key]["source"]))
        except Exception as exc:
            passed = False
            row = {"model": key, "passed": False, "error": str(exc)}
        print(json.dumps(row), flush=True)
        if args.results:
            with args.results.open("a", encoding="utf-8") as out:
                print(json.dumps(row), file=out)
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
