import json
import os
import stat
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

SHIM = Path(__file__).resolve().parents[1] / "harness" / "hx_remote.py"

FAKE_VERIFIER = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import json, pathlib, sys
    name = sys.argv[1]
    root = pathlib.Path(sys.argv[sys.argv.index("--workspace") + 1])
    payload = json.load(sys.stdin)
    with (root / "hooks.jsonl").open("a") as handle:
        handle.write(json.dumps({"hook": name, **payload}) + "\\n")
    mode = (root / "fake-mode").read_text().strip() if (root / "fake-mode").exists() else ""
    if name == "stop-hook":
        if mode == "block":
            print(json.dumps({"decision": "block", "reason": "baseline evidence is missing"}))
        elif mode == "garbage":
            print("not json")
        elif mode == "crash":
            sys.exit(1)
        else:
            print("{}")
    elif name == "session-hook":
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "recovery packet"}}))
    elif name == "behavior-hook" and payload.get("hook_event_name") == "PostToolUseFailure":
        print(json.dumps({"hookSpecificOutput": {"additionalContext": "mirror text"}}))
    """
)


class RemoteShimTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        base = Path(self.temp.name).resolve()
        self.campaign = base / "campaign"
        self.campaign.mkdir()
        (self.campaign / "verifier-config.json").write_text("{}")
        self.shared = base / "shared"
        self.shared.mkdir()
        (self.shared / "ASSETS.md").write_text("assets")
        self.outside = base / "outside.txt"
        self.outside.write_text("private")
        self.verifier = base / "bin" / "inference-verifier"
        self.verifier.parent.mkdir()
        self.verifier.write_text(FAKE_VERIFIER)
        self.verifier.chmod(self.verifier.stat().st_mode | stat.S_IXUSR)

    def tearDown(self):
        self.temp.cleanup()

    def call(self, **request):
        request = {
            "workspace": str(self.campaign), "verifier": str(self.verifier),
            "session": "session-1", "readable": [str(self.shared)], **request,
        }
        done = subprocess.run([sys.executable, str(SHIM)], input=json.dumps(request),
                              capture_output=True, text=True, timeout=60)
        return json.loads(done.stdout.strip().splitlines()[-1])

    def hooks(self):
        path = self.campaign / "hooks.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def test_run_brackets_the_command_with_hooks(self):
        reply = self.call(op="run", command='echo "$HX_SESSION_ID:$CLAUDE_CODE_SESSION_ID"; pwd', description="probe")
        self.assertEqual(reply["exit_code"], 0)
        self.assertIn("session-1:session-1", reply["stdout"])
        self.assertIn(str(self.campaign), reply["stdout"])
        events = self.hooks()
        self.assertEqual([event["hook_event_name"] for event in events], ["PreToolUse", "PostToolUse"])
        self.assertEqual(events[0]["tool_use_id"], events[1]["tool_use_id"])
        self.assertEqual(events[0]["tool_name"], "Bash")
        self.assertEqual(events[0]["tool_input"]["description"], "probe")
        self.assertEqual({event["session_id"] for event in events}, {"session-1"})
        self.assertTrue((self.campaign / reply["full_output"]).is_file())

    def test_failed_command_reports_failure_and_returns_the_mirror(self):
        reply = self.call(op="run", command="echo broken >&2; exit 7")
        self.assertEqual(reply["exit_code"], 7)
        self.assertIn("broken", reply["stderr"])
        self.assertEqual(reply["mirrors"], ["mirror text"])
        self.assertEqual(self.hooks()[-1]["hook_event_name"], "PostToolUseFailure")
        self.assertIn("exit_code=7", self.hooks()[-1]["tool_response"])

    def test_verifier_command_resolves_first_on_path(self):
        reply = self.call(op="run", command="command -v inference-verifier")
        self.assertEqual(reply["stdout"].strip(), str(self.verifier))

    def test_timeout_stops_the_command(self):
        reply = self.call(op="run", command="sleep 30", timeout=1)
        self.assertTrue(reply["timed_out"])
        self.assertLess(reply["seconds"], 20)
        self.assertEqual(self.hooks()[-1]["hook_event_name"], "PostToolUseFailure")

    def test_dangerous_commands_are_refused_before_any_hook(self):
        for command in ("sudo ls", "cd target && git push origin main", "curl -L https://example.com/x",
                        "pkill -f python", "huggingface-cli download org/model", "nvidia-smi --gpu-reset"):
            reply = self.call(op="run", command=command)
            self.assertTrue(reply.get("refused"), command)
        self.assertEqual(self.hooks(), [])

    def test_ordinary_commands_are_not_refused(self):
        for command in ("git -C . status || true", "echo pushing forward", "kill -0 $$"):
            self.assertNotIn("refused", self.call(op="run", command=command), command)

    def test_detached_command_writes_its_exit_code(self):
        reply = self.call(op="run", command="echo finished", detach=True, log="logs/job.log")
        self.assertTrue(reply["detached"])
        exit_file = self.campaign / reply["exit_file"]
        for _ in range(100):
            if exit_file.exists() and exit_file.read_text().strip():
                break
            subprocess.run(["sleep", "0.05"])
        self.assertEqual(exit_file.read_text().strip(), "0")
        self.assertIn("finished", (self.campaign / "logs/job.log").read_text())

    def test_detached_log_must_stay_inside_the_campaign(self):
        self.assertTrue(self.call(op="run", command="true", detach=True, log="../escape.log")["refused"])

    def test_put_and_get_stay_inside_the_campaign(self):
        import base64
        payload = base64.b64encode(b"print(1)\n").decode()
        reply = self.call(op="put", path="scripts/probe.py", content_b64=payload)
        self.assertTrue(reply["created"])
        self.assertEqual((self.campaign / "scripts/probe.py").read_text(), "print(1)\n")
        self.assertEqual([event["tool_name"] for event in self.hooks()], ["Write", "Write"])
        self.assertTrue(self.call(op="put", path=str(self.outside), content_b64=payload)["refused"])
        self.assertTrue(self.call(op="put", path="../outside.txt", content_b64=payload)["refused"])
        self.assertEqual(self.outside.read_text(), "private")
        fetched = self.call(op="get", path="scripts/probe.py")
        self.assertEqual(base64.b64decode(fetched["content_b64"]), b"print(1)\n")
        self.assertIn("content_b64", self.call(op="get", path=str(self.shared / "ASSETS.md")))
        self.assertTrue(self.call(op="get", path=str(self.outside))["refused"])

    def test_shared_assets_are_readable_but_not_writable(self):
        import base64
        reply = self.call(op="put", path=str(self.shared / "ASSETS.md"), content_b64=base64.b64encode(b"x").decode())
        self.assertTrue(reply["refused"])
        self.assertEqual((self.shared / "ASSETS.md").read_text(), "assets")

    def test_bulk_upload_records_one_write_per_file(self):
        reply = self.call(op="note_writes", paths=["target/a.py", "target/b.py", "../../escape.py"])
        self.assertEqual(reply["recorded"], 2)
        self.assertEqual(len(self.hooks()), 4)

    def test_session_returns_the_recovery_packet(self):
        reply = self.call(op="session", source="resume")
        self.assertEqual(reply["context"], "recovery packet")
        self.assertEqual(self.hooks()[0]["source"], "resume")

    def test_stop_allows_only_an_explicit_release(self):
        self.assertEqual(self.call(op="stop")["decision"], "allow")
        (self.campaign / "fake-mode").write_text("block")
        blocked = self.call(op="stop", stop_hook_active=True)
        self.assertEqual((blocked["decision"], blocked["reason"]), ("block", "baseline evidence is missing"))
        self.assertTrue(self.hooks()[-1]["stop_hook_active"])

    def test_stop_fails_closed_when_the_verifier_gives_no_decision(self):
        for mode in ("garbage", "crash"):
            (self.campaign / "fake-mode").write_text(mode)
            self.assertEqual(self.call(op="stop")["decision"], "block", mode)

    def test_a_directory_without_a_campaign_is_rejected(self):
        os.remove(self.campaign / "verifier-config.json")
        self.assertIn("not a verifier campaign", self.call(op="run", command="true")["error"])


if __name__ == "__main__":
    unittest.main()
