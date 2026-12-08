import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from flashrt_desk.server import Server
from flashrt_desk.service import Desk, Problem, worker_command


class DeploymentTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp.name)
        self.desk = Desk(self.directory)
        self.config = {"model": "desk-guide", "device": "local", "offline": True}

    def tearDown(self):
        self.desk.close()
        self.desk.db.close()
        self.temp.cleanup()

    def wait_for(self, key, status):
        end = time.monotonic() + 8
        while time.monotonic() < end:
            job = self.desk.detail(key)
            if job["status"] == status:
                return job
            time.sleep(0.02)
        self.fail(str(self.desk.detail(key)))

    def test_lifecycle_and_duplicate_configuration(self):
        self.assertIn("cpu", self.desk.probe("local")["info"]["devices"])
        job = self.desk.deploy(self.config)["id"]
        self.wait_for(job, "ready")
        with self.assertRaises(Problem) as duplicate:
            self.desk.deploy(self.config)
        self.assertEqual(duplicate.exception.status, 409)
        answer = self.desk.infer(job, {"text": "How do I connect to a remote device?"})
        self.assertIn("SSH", answer["output"]["text"])
        self.assertEqual(self.desk.stop(job)["status"], "stopped")
        with self.assertRaises(Problem):
            self.desk.infer(job, {"text": "How do I connect to a remote device?"})
        another = self.desk.deploy(self.config)["id"]
        self.assertNotEqual(another, job)
        self.assertTrue(self.desk.detail(job)["logs"])

    def test_failed_worker_and_invalid_backend(self):
        dev = self.desk.add_device(
            {
                "name": "missing interpreter",
                "kind": "local",
                "python": str(self.directory / "missing" / "python"),
            }
        )
        self.assertIn("error", self.desk.probe(dev["id"])["info"])
        key = self.desk.deploy(dict(self.config, device=dev["id"]))["id"]
        self.assertTrue(self.wait_for(key, "failed")["error"])
        with self.assertRaises(Problem):
            self.desk.deploy(dict(self.config, target="mps"))

    def test_jump_host_and_input_validation(self):
        entry = {
            "name": "Remote GPU",
            "kind": "ssh",
            "host": "user@lab",
            "python": "python3",
            "jump_host": "gateway",
        }
        dev = self.desk.add_device(entry)
        cmd = worker_command(dev)
        self.assertEqual(cmd[cmd.index("-J") + 1], "gateway")
        self.assertEqual(cmd[cmd.index("--") + 1], "user@lab")
        with self.assertRaises(Problem):
            self.desk.add_device(dict(entry, jump_host="-bad"))
        with self.assertRaises(Problem):
            self.desk.add_device(entry)
        direct = self.desk.add_device(dict(entry, jump_host=""))
        self.assertNotIn("-J", worker_command(direct))

    def test_default_device_and_worker_directory(self):
        self.assertEqual(self.desk.default_device(), "local")
        dev = self.desk.add_device(
            {"name": "Remote", "kind": "ssh", "host": "worker", "python": "python3"}
        )
        saved = self.desk.configure_device(
            dev["id"], {"directory": "~/models", "default": True}
        )
        self.assertEqual(saved["directory"], "~/models")
        saved = self.desk.configure_device(
            dev["id"],
            {
                "directory": "~/models",
                "default": True,
                "weight_paths": {"qwen3-small": "~/weights/chat"},
            },
        )
        self.assertEqual(
            self.desk.device(dev["id"])["weight_paths"],
            {"qwen3-small": "~/weights/chat"},
        )
        with self.assertRaises(Problem):
            self.desk.configure_device(
                dev["id"],
                {"default": True, "weight_paths": {"qwen3-small": "relative"}},
            )
        self.assertEqual(self.desk.state()["default_device"], dev["id"])
        self.desk.configure_device(dev["id"], {"default": False, "directory": ""})
        self.assertEqual(self.desk.default_device(), "local")
        self.desk.configure_device(
            "local", {"directory": str(self.directory / "missing"), "default": True}
        )
        key = self.desk.deploy(self.config)["id"]
        self.assertIn("No such file", self.wait_for(key, "failed")["error"])

    def test_imported_generation_preset(self):
        entry = {
            "name": "Custom image",
            "source": "/weights",
            "adapter": "diffusion",
            "preset": "ssd-1b",
        }
        card = self.desk.add_model(entry)
        self.assertEqual(
            self.desk.model(card["id"])["generation"],
            self.desk.model("ssd-1b")["generation"],
        )
        with self.assertRaises(Problem):
            self.desk.add_model(dict(entry, preset="cogvideox-2b"))
        legacy = self.desk.add_model(dict(entry, preset=""))
        self.assertEqual(
            legacy["generation"], self.desk.model("sdxl-turbo")["generation"]
        )

    def test_stop_during_startup(self):
        key = self.desk.deploy(self.config)["id"]
        self.assertEqual(self.desk.stop(key)["status"], "stopped")
        self.desk.close()
        self.assertFalse(self.desk.live)

    def test_persistence_and_stale_job_recovery(self):
        custom = self.desk.add_model(
            {"name": "Compatible Chat", "source": "/weights", "adapter": "chat"}
        )
        previous_card = dict(
            custom,
            kind="Legacy category",
            example="Legacy prompt",
            author="Legacy adapter",
        )
        self.desk.write(
            "UPDATE models SET card=? WHERE id=?",
            (json.dumps(previous_card), custom["id"]),
        )
        key = self.desk.deploy(self.config)["id"]
        self.wait_for(key, "ready")
        self.desk.close()
        self.desk.write("UPDATE jobs SET status='ready' WHERE id=?", (key,))
        self.desk.db.close()
        self.desk = Desk(self.directory)
        self.assertEqual(self.desk.model(custom["id"]), custom)
        self.assertIn(custom, self.desk.state()["models"])
        self.assertEqual(self.desk.detail(key)["status"], "stopped")
        self.assertTrue(self.desk.detail(key)["logs"])

    def test_http_contract(self):
        server = Server(0, self.desk)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        try:
            with urlopen(base + "/") as response:
                self.assertIn("FlashRT Desk", response.read().decode())
            with urlopen(base + "/api/state") as response:
                state = json.load(response)
                self.assertIn("chat", state["requirements"])

            def post(origin):
                return Request(
                    base + "/api/deployments",
                    data=json.dumps(self.config).encode(),
                    headers={
                        "Origin": origin,
                        "X-Desk-Client": "1",
                        "Content-Type": "application/json",
                    },
                )

            with self.assertRaises(HTTPError) as cross_origin:
                urlopen(post("https://example.org"))
            self.assertEqual(cross_origin.exception.code, 403)
            cross_origin.exception.close()
            with urlopen(post(base)) as response:
                self.assertEqual(response.status, 202)
                self.wait_for(json.load(response)["id"], "ready")
        finally:
            server.shutdown()
            thread.join()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
