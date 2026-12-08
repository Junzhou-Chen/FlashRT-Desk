import base64
import json
import queue
import re
import shlex
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
import zlib
from pathlib import Path

from .runner import REQUIRES

HERE = Path(__file__).parent
CATALOG = json.loads((HERE / "catalog.json").read_text())
MODELS = {item["id"]: item for item in CATALOG}
IMPORT_TEMPLATES = {}
for preset in CATALOG:
    if preset["adapter"] != "search":
        IMPORT_TEMPLATES.setdefault(preset["adapter"], preset)
ACTIVE = ("starting", "ready")
HOST = re.compile(r"(?:[A-Za-z0-9_][A-Za-z0-9_.-]*@)?[A-Za-z0-9_][A-Za-z0-9_.-]*")
PYTHON = re.compile(r"python(?:w|[0-9]+(?:\.[0-9]+)*)?(?:\.exe)?", re.I)


class Problem(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def token():
    return uuid.uuid4().hex[:16]


def imported_card(record):
    template = (
        MODELS[record["preset"]]
        if record.get("preset")
        else IMPORT_TEMPLATES[record["adapter"]]
    )
    return dict(
        template,
        id=record["id"],
        name=record["name"],
        source=record["source"],
        author="Custom model",
        description=record["source"],
        mark=record["name"][0].upper(),
    )


def string(data, name, length=200, optional=False):
    value = data.get(name, "")
    if (
        not isinstance(value, str)
        or len(value) > length
        or "\x00" in value
        or (not optional and not value.strip())
    ):
        raise Problem("Invalid field: " + name)
    return value.strip()


def interpreter(value):
    name = re.split(r"[\\/]", value)[-1]
    if not PYTHON.fullmatch(name) or any(ord(c) < 32 for c in value):
        raise Problem("Enter a Python interpreter name or an absolute path.")
    if value != name and not (
        value.startswith("/") or re.match(r"^[A-Za-z]:[\\/]", value)
    ):
        raise Problem("Use an absolute path for the Python interpreter.")
    return value


def worker_command(device):
    if device["kind"] == "local":
        return [device["python"], "-u", str(HERE / "runner.py")]
    blob = base64.b64encode(zlib.compress((HERE / "runner.py").read_bytes())).decode()
    script = f"import base64,zlib;exec(compile(zlib.decompress(base64.b64decode('{blob}')),'desk_worker','exec'))"
    return [
        "ssh",
        "-T",
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "ConnectTimeout=10",
        "-o",
        "ServerAliveInterval=15",
        "-o",
        "ServerAliveCountMax=2",
        *(
            ["-J", device["jump_host"], "-S", "~/.ssh/flashrt-%C"]
            if device.get("jump_host")
            else []
        ),
        "--",
        device["host"],
        shlex.join([device["python"], "-u", "-c", script]),
    ]


class Process:
    def __init__(self):
        self.child = None
        self.thread = None
        self.cancelled = False
        self.guard = threading.Lock()
        self.inference = threading.Lock()
        self.responses = queue.Queue()

    def close(self, graceful=False):
        with self.guard:
            self.cancelled = True
            child = self.child
        if child and child.poll() is None:
            if graceful:
                try:
                    child.stdin.close()
                    child.wait(timeout=15)
                    return
                except (OSError, ValueError, subprocess.TimeoutExpired):
                    pass
            try:
                child.terminate()
            except ProcessLookupError:
                return
            try:
                child.wait(timeout=4)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


class Desk:
    def __init__(self, directory):
        directory.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(directory / "desk.sqlite3", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.live = {}
        self.closing = False
        with self.db:
            self.db.executescript(
                """
                CREATE TABLE IF NOT EXISTS devices(id TEXT PRIMARY KEY,name TEXT,kind TEXT,host TEXT,python TEXT,info TEXT,checked REAL);
                CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,model TEXT,device TEXT,source TEXT,target TEXT,offline INTEGER,
                    status TEXT,actual TEXT,created REAL,error TEXT);
                CREATE TABLE IF NOT EXISTS logs(id INTEGER PRIMARY KEY,job TEXT,stamp REAL,line TEXT);
                CREATE INDEX IF NOT EXISTS log_job ON logs(job,id);
                CREATE TABLE IF NOT EXISTS models(id TEXT PRIMARY KEY,card TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS preferences(name TEXT PRIMARY KEY, value TEXT NOT NULL);
            """
            )
            columns = {row[1] for row in self.db.execute("PRAGMA table_info(devices)")}
            for column in ("jump_host", "directory", "weight_paths"):
                if column not in columns:
                    self.db.execute(
                        f"ALTER TABLE devices ADD COLUMN {column} TEXT NOT NULL DEFAULT ''"
                    )
            self.db.execute(
                "INSERT INTO devices(id,name,kind,host,python,info,checked) VALUES ('local','This computer','local','',?,NULL,NULL) "
                "ON CONFLICT(id) DO UPDATE SET name=excluded.name WHERE devices.name != excluded.name",
                (sys.executable,),
            )
            self.db.execute(
                "UPDATE jobs SET status='stopped',error='The previous workbench session ended. Redeploy to start the service again.' WHERE status IN ('starting','ready')"
            )

    def rows(self, sql, values=()):
        with self.lock:
            return [dict(row) for row in self.db.execute(sql, values)]

    def write(self, sql, values=()):
        with self.lock, self.db:
            return self.db.execute(sql, values)

    def device(self, key):
        rows = self.rows("SELECT * FROM devices WHERE id=?", (key,))
        if not rows:
            raise Problem("Device not found.", 404)
        return self.unpack(rows[0])

    @staticmethod
    def unpack(row):
        row["info"] = json.loads(row["info"]) if row["info"] else None
        row["weight_paths"] = json.loads(row["weight_paths"] or "{}")
        return row

    def state(self):
        return dict(
            requirements=REQUIRES,
            default_device=self.default_device(),
            models=[
                *CATALOG,
                *(
                    imported_card(json.loads(r["card"]))
                    for r in self.rows("SELECT card FROM models ORDER BY rowid")
                ),
            ],
            devices=[
                self.unpack(r)
                for r in self.rows("SELECT * FROM devices ORDER BY rowid")
            ],
            jobs=self.rows("SELECT * FROM jobs ORDER BY created DESC"),
        )

    def model(self, key):
        if key in MODELS:
            return MODELS[key]
        rows = self.rows("SELECT card FROM models WHERE id=?", (key,))
        if not rows:
            raise Problem("Model not registered.", 404)
        return imported_card(json.loads(rows[0]["card"]))

    def add_model(self, data):
        adapter = string(data, "adapter")
        if adapter not in IMPORT_TEMPLATES:
            raise Problem("Unsupported model adapter.")
        name, source = string(data, "name", 80), string(data, "source", 700)
        preset = string(data, "preset", optional=True)
        if preset and (preset not in MODELS or MODELS[preset]["adapter"] != adapter):
            raise Problem("Choose a preset that matches the model adapter.")
        record = dict(
            id=token(), name=name, source=source, adapter=adapter, preset=preset
        )
        self.write("INSERT INTO models VALUES(?,?)", (record["id"], json.dumps(record)))
        return imported_card(record)

    def add_device(self, data):
        name = string(data, "name", 60)
        kind = data.get("kind")
        if kind not in ("ssh", "local"):
            raise Problem("Invalid device type.")
        host = string(data, "host") if kind == "ssh" else ""
        if host and not HOST.fullmatch(host):
            raise Problem("Enter an SSH host alias or user@host.")
        jump_host = string(data, "jump_host", optional=True) if kind == "ssh" else ""
        if jump_host and not HOST.fullmatch(jump_host):
            raise Problem("Enter a single SSH jump host alias or user@host.")
        py = interpreter(string(data, "python", 500))
        with self.lock:
            if self.rows(
                "SELECT id FROM devices WHERE kind=? AND host=? AND python=? AND jump_host=?",
                (kind, host, py, jump_host),
            ):
                raise Problem(
                    "This device and interpreter are already registered.", 409
                )
            key = token()
            self.write(
                "INSERT INTO devices(id,name,kind,host,python,jump_host) VALUES (?,?,?,?,?,?)",
                (key, name, kind, host, py, jump_host),
            )
        return self.device(key)

    def default_device(self):
        rows = self.rows("SELECT value FROM preferences WHERE name='default_device'")
        return rows[0]["value"] if rows else "local"

    def configure_device(self, key, data):
        device = self.device(key)
        directory = string(data, "directory", 500, optional=True)
        preferred = data.get("default")
        if not isinstance(preferred, bool):
            raise Problem("The default-device option must be true or false.")
        paths = data.get("weight_paths", device["weight_paths"])
        if not isinstance(paths, dict):
            raise Problem(
                "Weight paths must map model IDs to directories on this device."
            )
        cleaned = {}
        for ident, path in paths.items():
            if self.model(ident)["adapter"] == "search":
                raise Problem("Desk Guide uses built-in content.")
            value = string({"path": path}, "path", 700)
            if not (
                value.startswith(("/", "~/")) or re.match(r"^[A-Za-z]:[\\/]", value)
            ):
                raise Problem(
                    "Use an absolute path or a path under ~/ for model weights."
                )
            cleaned[ident] = value
        with self.lock, self.db:
            self.db.execute(
                "UPDATE devices SET weight_paths=? WHERE id=?",
                (json.dumps(cleaned), key),
            )
            self.db.execute(
                "UPDATE devices SET directory=? WHERE id=?", (directory, key)
            )
            if preferred:
                self.db.execute(
                    "INSERT OR REPLACE INTO preferences VALUES ('default_device',?)",
                    (key,),
                )
            else:
                self.db.execute(
                    "DELETE FROM preferences WHERE name='default_device' AND value=?",
                    (key,),
                )
        return self.device(key)

    def probe(self, key):
        dev = self.device(key)
        try:
            done = subprocess.run(
                worker_command(dev),
                input=json.dumps(dict(op="probe", directory=dev["directory"])) + "\n",
                text=True,
                capture_output=True,
                timeout=45,
            )
            msgs = [
                json.loads(line)
                for line in done.stdout.splitlines()
                if line.startswith("{")
            ]
            msg = next((m for m in msgs if m.get("type") == "probe"), None)
            if not msg:
                raise ValueError(
                    (msgs[-1].get("message") if msgs else done.stderr[-1000:])
                    or "The device returned no environment information."
                )
            info = msg["info"]
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            info = {"error": str(exc)}
        self.write(
            "UPDATE devices SET info=?, checked=? WHERE id=?",
            (json.dumps(info), time.time(), key),
        )
        return self.device(key)

    def log(self, key, line):
        if not line.strip():
            return
        with self.lock, self.db:
            self.db.execute(
                "INSERT INTO logs(job,stamp,line) VALUES(?,?,?)",
                (key, time.time(), line.strip()[-1800:]),
            )
            self.db.execute(
                "DELETE FROM logs WHERE job=? AND id < (SELECT id FROM logs WHERE job=? ORDER BY id DESC LIMIT 1 OFFSET 159)",
                (key, key),
            )

    def detail(self, key):
        rows = self.rows("SELECT * FROM jobs WHERE id=?", (key,))
        if not rows:
            raise Problem("Deployment not found.", 404)
        return dict(
            **rows[0],
            logs=self.rows(
                "SELECT stamp,line FROM logs WHERE job=? ORDER BY id", (key,)
            ),
        )

    def deploy(self, data):
        model = self.model(string(data, "model"))
        device = self.device(string(data, "device"))
        source = string(data, "source", 700, optional=True) or model["source"]
        if model["adapter"] == "search":
            source = model["source"]
        target = data.get("target", "auto")
        if target not in ("auto", "cpu", "mps", "cuda", "rocm") or (
            model["adapter"] == "search" and target not in ("cpu", "auto")
        ):
            raise Problem("This model cannot use the selected compute backend.")
        offline = data.get("offline", False)
        if not isinstance(offline, bool):
            raise Problem("The offline option must be true or false.")
        with self.lock:
            if self.closing:
                raise Problem("The workbench is shutting down.", 503)
            if self.rows(
                "SELECT id FROM jobs WHERE model=? AND device=? AND source=? AND target=? AND offline=? AND status IN ('starting','ready')",
                (model["id"], device["id"], source, target, offline),
            ):
                raise Problem(
                    "A deployment with these settings is already active. Open the existing deployment.",
                    409,
                )
            key, process = token(), Process()
            self.write(
                "INSERT INTO jobs VALUES(?,?,?,?,?,?,'starting','',?,'')",
                (key, model["id"], device["id"], source, target, offline, time.time()),
            )
            self.live[key] = process
            self.log(key, "Connecting to " + device["name"])
            cfg = dict(
                op="load",
                adapter=model["adapter"],
                generation=model.get("generation"),
                directory=device["directory"],
                source=source,
                target=target,
                offline=offline,
            )
            process.thread = threading.Thread(
                target=self.run, args=(key, process, device, cfg), daemon=True
            )
            process.thread.start()
        return self.detail(key)

    def run(self, key, proc, dev, config):
        err_thread = None
        child = None
        try:
            with proc.guard:
                if proc.cancelled:
                    return
                child = subprocess.Popen(
                    worker_command(dev),
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                )
                proc.child = child

            def stderr():
                for line in child.stderr:
                    self.log(key, line)

            err_thread = threading.Thread(target=stderr, daemon=True)
            err_thread.start()
            self.send(child, config)
            for line in child.stdout:
                try:
                    event = json.loads(line)
                except ValueError:
                    self.log(key, line)
                    continue
                kind = event.get("type")
                if kind == "ready":
                    with self.lock:
                        if self.write(
                            "UPDATE jobs SET status='ready',actual=? WHERE id=? AND status='starting'",
                            (event["target"], key),
                        ).rowcount:
                            self.log(
                                key, "Model ready. You can now send a test request."
                            )
                elif kind in ("result", "request_error"):
                    proc.responses.put(event)
                elif kind == "error":
                    raise RuntimeError(event["message"])
                elif kind == "log":
                    self.log(key, event["message"])
            if err_thread:
                err_thread.join(timeout=2)
            recent = self.rows(
                "SELECT line FROM logs WHERE job=? ORDER BY id DESC LIMIT 1", (key,)
            )
            raise RuntimeError(
                "Worker exited: " + (recent[0]["line"] if recent else str(child.wait()))
            )
        except Exception as exc:
            with self.lock:
                if self.write(
                    "UPDATE jobs SET status='failed',error=? WHERE id=? AND status IN ('starting','ready')",
                    (str(exc)[:2000], key),
                ).rowcount:
                    self.log(key, str(exc))
        finally:
            proc.close()
            if err_thread:
                err_thread.join(timeout=3)
            if child:
                for pipe in (child.stdin, child.stdout, child.stderr):
                    pipe.close()
            proc.responses.put(
                {"type": "request_error", "message": "The service has stopped."}
            )
            with self.lock:
                self.live.pop(key, None)

    @staticmethod
    def send(child, data):
        child.stdin.write(json.dumps(data, ensure_ascii=True) + "\n")
        child.stdin.flush()

    def stop(self, key):
        with self.lock:
            job = self.detail(key)
            if self.write(
                "UPDATE jobs SET status='stopped' WHERE id=? AND status IN ('starting','ready')",
                (key,),
            ).rowcount:
                self.log(key, "Service stop requested.")
            proc = self.live.get(key)
        if proc:
            proc.close(
                graceful=job["status"] == "ready" and not proc.inference.locked()
            )
        return self.detail(key)

    def infer(self, key, data):
        job = self.detail(key)
        model = self.model(job["model"])
        prompt = string(data, "text", 8192, optional=model["adapter"] == "classify")
        image = (
            string(data, "image", 8 * 1024 * 1024)
            if model["adapter"] in ("vision", "classify")
            else ""
        )
        limit = data.get("limit", 96)
        if type(limit) is not int or not 1 <= limit <= 512:
            raise Problem("The output limit must be between 1 and 512 tokens.")
        with self.lock:
            proc = self.live.get(key)
        if not proc or job["status"] != "ready":
            raise Problem("Start the service before sending a request.", 409)
        if not proc.inference.acquire(blocking=False):
            raise Problem("An inference request is already in progress.", 409)
        try:
            start = time.monotonic()
            self.send(proc.child, dict(text=prompt, image=image, limit=limit))
            try:
                reply = proc.responses.get(timeout=300)
            except queue.Empty:
                self.stop(key)
                raise Problem(
                    "Inference timed out. The service stopped. Redeploy to try again.",
                    504,
                )
            if reply["type"] != "result":
                raise Problem(reply["message"], 422)
            elapsed = round((time.monotonic() - start) * 1000, 1)
            self.log(key, f"Inference completed in {elapsed} ms")
            return dict(output=reply["output"], elapsed_ms=elapsed)
        except (OSError, ValueError) as exc:
            raise Problem("The connection to the worker is closed.", 409) from exc
        finally:
            proc.inference.release()

    def close(self):
        with self.lock:
            self.closing = True
            processes = list(self.live.items())
        for key, proc in processes:
            self.stop(key)
            proc.thread.join()
