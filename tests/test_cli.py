import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from flashrt_desk.server import Server
from flashrt_desk.service import Desk


class TerminalWorkflowTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.desk = Desk(self.directory)
        self.addCleanup(self.desk.close)
        server = Server(0, self.desk)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.port = str(server.server_port)

    def cli(self, *args, success=True):
        result = subprocess.run(
            [sys.executable, "-m", "flashrt_desk.cli", "--port", self.port, *args],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode == 0, success, result.stderr)
        return result.stdout.strip() if success else result.stderr.strip()

    def test_terminal_guide_run_and_recovery(self):
        run = self.cli("deploy", "desk-guide", "--device", "local", "--target", "cpu")
        self.assertIn(run, self.cli("runs"))
        self.assertIn("Model ready", self.cli("status", run))
        path = self.directory / "answer.txt"
        self.assertEqual(
            self.cli("ask", run, "--text", "SSH", "--output", str(path)), str(path)
        )
        self.assertIn("SSH", path.read_text())
        self.assertIn(
            "exists",
            self.cli("ask", run, "--text", "SSH", "--output", str(path), success=False),
        )
        self.assertEqual(self.cli("stop", run), "stopped")
        self.assertIn(
            "Start the service", self.cli("ask", run, "--text", "SSH", success=False)
        )

    def test_model_import_and_device_defaults(self):
        model = self.cli(
            "import-model",
            "Chat fixture",
            "--preset",
            "qwen3-small",
            "--source",
            "example/chat",
        )
        self.assertIn(model, self.cli("models"))
        device = self.cli(
            "add-device", "Test interpreter", "--python", str(self.directory / "python")
        )
        self.assertIn(device, self.cli("devices"))
        self.desk.configure_device(
            device, {"weight_paths": {model: "/models/chat"}, "default": False}
        )
        # A missing interpreter prevents downloads while exercising a real failed deployment.
        self.cli("deploy", model, "--device", device, success=False)
        job = self.desk.state()["jobs"][0]
        self.assertEqual(
            (job["source"], job["offline"], job["status"]),
            ("/models/chat", 1, "failed"),
        )
