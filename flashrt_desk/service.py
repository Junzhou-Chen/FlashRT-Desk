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
ACTIVE = ("starting", "ready")
HOST = re.compile(r"(?:[A-Za-z0-9_][A-Za-z0-9_.-]*@)?[A-Za-z0-9_][A-Za-z0-9_.-]*")
PYTHON = re.compile(r"python(?:w|[0-9]+(?:\.[0-9]+)*)?(?:\.exe)?", re.I)


class Problem(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def token():
    return uuid.uuid4().hex[:16]


def string(data, name, length=200, optional=False):
    value = data.get(name, "")
    if (
        not isinstance(value, str)
        or len(value) > length
        or "\x00" in value
        or (not optional and not value.strip())
    ):
        raise Problem("请检查字段 " + name)
    return value.strip()


def interpreter(value):
    name = re.split(r"[\\/]", value)[-1]
    if not PYTHON.fullmatch(name) or any(ord(c) < 32 for c in value):
        raise Problem("请填写 Python 解释器名称或绝对路径")
    if value != name and not (
        value.startswith("/") or re.match(r"^[A-Za-z]:[\\/]", value)
    ):
        raise Problem("Python 路径需要使用绝对路径")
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

    def close(self):
        with self.guard:
            self.cancelled = True
            child = self.child
        if child and child.poll() is None:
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
            """
            )
            self.db.execute(
                "INSERT OR IGNORE INTO devices VALUES ('local','本机','local','',?,NULL,NULL)",
                (sys.executable,),
            )
            self.db.execute(
                "UPDATE jobs SET status='stopped',error='上次工作台已关闭，服务需要重新启动' WHERE status IN ('starting','ready')"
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
            raise Problem("设备不存在", 404)
        return self.unpack(rows[0])

    @staticmethod
    def unpack(row):
        row["info"] = json.loads(row["info"]) if row["info"] else None
        return row

    def state(self):
        return dict(
            requirements=REQUIRES,
            models=[
                *CATALOG,
                *(
                    json.loads(r["card"])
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
            raise Problem("未注册的模型", 404)
        return json.loads(rows[0]["card"])

    def add_model(self, data):
        adapter = string(data, "adapter")
        template = next(
            (m for m in CATALOG if m["adapter"] == adapter and adapter != "search"),
            None,
        )
        if template is None:
            raise Problem("不支持的模型适配器")
        name, source = string(data, "name", 80), string(data, "source", 700)
        item = dict(
            template,
            id=token(),
            name=name,
            source=source,
            author="自定义模型",
            description=source,
            mark=name[0].upper(),
        )
        self.write("INSERT INTO models VALUES(?,?)", (item["id"], json.dumps(item)))
        return item

    def add_device(self, data):
        name = string(data, "name", 60)
        kind = data.get("kind")
        if kind not in ("ssh", "local"):
            raise Problem("设备类型无效")
        host = string(data, "host") if kind == "ssh" else ""
        if host and not HOST.fullmatch(host):
            raise Problem("请输入 SSH 别名或 user@host")
        py = interpreter(string(data, "python", 500))
        with self.lock:
            if self.rows(
                "SELECT id FROM devices WHERE kind=? AND host=? AND python=?",
                (kind, host, py),
            ):
                raise Problem("这个设备环境已存在", 409)
            key = token()
            self.write(
                "INSERT INTO devices VALUES (?,?,?,?,?,NULL,NULL)",
                (key, name, kind, host, py),
            )
        return self.device(key)

    def probe(self, key):
        dev = self.device(key)
        try:
            done = subprocess.run(
                worker_command(dev),
                input='{"op":"probe"}\n',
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
                    or "设备未返回环境信息"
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
            raise Problem("部署不存在", 404)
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
            raise Problem("所选计算设备不适用")
        offline = data.get("offline", False)
        if not isinstance(offline, bool):
            raise Problem("离线选项无效")
        with self.lock:
            if self.closing:
                raise Problem("工作台正在关闭", 503)
            if self.rows(
                "SELECT id FROM jobs WHERE model=? AND device=? AND source=? AND target=? AND offline=? AND status IN ('starting','ready')",
                (model["id"], device["id"], source, target, offline),
            ):
                raise Problem("已有相同配置的服务，请打开现有部署", 409)
            key, process = token(), Process()
            self.write(
                "INSERT INTO jobs VALUES(?,?,?,?,?,?,'starting','',?,'')",
                (key, model["id"], device["id"], source, target, offline, time.time()),
            )
            self.live[key] = process
            self.log(key, "正在连接 " + device["name"])
            cfg = dict(
                op="load",
                adapter=model["adapter"],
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
                            self.log(key, "模型已就绪，可以发送测试请求")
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
                "工作进程退出：" + (recent[0]["line"] if recent else str(child.wait()))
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
            proc.responses.put({"type": "request_error", "message": "服务已退出"})
            with self.lock:
                self.live.pop(key, None)

    @staticmethod
    def send(child, data):
        child.stdin.write(json.dumps(data, ensure_ascii=True) + "\n")
        child.stdin.flush()

    def stop(self, key):
        with self.lock:
            self.detail(key)
            if self.write(
                "UPDATE jobs SET status='stopped' WHERE id=? AND status IN ('starting','ready')",
                (key,),
            ).rowcount:
                self.log(key, "已请求停止服务")
            proc = self.live.get(key)
        if proc:
            proc.close()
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
            raise Problem("输出长度应在 1 到 512 之间")
        with self.lock:
            proc = self.live.get(key)
        if not proc or job["status"] != "ready":
            raise Problem("请先启动服务", 409)
        if not proc.inference.acquire(blocking=False):
            raise Problem("上一条推理请求仍在运行", 409)
        try:
            start = time.monotonic()
            self.send(proc.child, dict(text=prompt, image=image, limit=limit))
            try:
                reply = proc.responses.get(timeout=300)
            except queue.Empty:
                self.stop(key)
                raise Problem("推理超时，服务已停止，可重新部署", 504)
            if reply["type"] != "result":
                raise Problem(reply["message"], 422)
            elapsed = round((time.monotonic() - start) * 1000, 1)
            self.log(key, f"完成一次推理 · {elapsed} ms")
            return dict(output=reply["output"], elapsed_ms=elapsed)
        except (OSError, ValueError) as exc:
            raise Problem("服务连接已关闭", 409) from exc
        finally:
            proc.inference.release()

    def close(self):
        with self.lock:
            self.closing = True
            processes = list(self.live.items())
        for key, proc in processes:
            self.stop(key)
            proc.thread.join()
