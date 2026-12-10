# Verifier harness adapter

This directory runs a verifier-guided optimization campaign on a remote GPU device while the worker agent stays on the controller. It is the harness counterpart of a prompt-only run: the worker is not asked to follow a procedure; its actions are recorded, and its attempt to finish is checked, by code that runs on the device.

The verifier is the Inference Verifier from the FlashRT-PAI repository (`Inference-Verifier-RHI/`). It is not vendored here. Install it on the device from that repository and point the adapter at it.

## Why an adapter is needed

The verifier attaches to an agent through lifecycle hooks: one at session start, one around every tool call, one when the agent tries to stop. Its shipped integrations assume the agent CLI runs on the GPU machine. FlashRT Desk's layout is the opposite: the controller is a laptop and the device is reached over SSH, often without an agent CLI or model credentials on it.

The adapter moves the hooks to the device and leaves the agent where it is:

| Verifier boundary | Where it runs | Who triggers it |
|---|---|---|
| Session start and recovery packet (`session-hook`) | device | the driver, once per worker turn |
| Action and result capture (`behavior-hook`) | device | `hx_remote.py`, around every worker command, upload and read |
| Stop check (`stop-hook`) | device | the driver, when the worker ends a turn |

The worker has one way to reach the device, `hx.py`. Because that single path writes the ledger, a worker that forgets or declines to report an action still leaves a record of it.

## Files

- `hx.py`: controller side. Worker commands (`run`, `put`, `get`, `pull`, `push`) and driver commands (`session`, `stop`, `install`).
- `hx_remote.py`: device side. Standard library only; `hx install` copies it to the device.
- `workloads/`: pinned workloads and measurement protocols, one directory per model and device.
- `../tests/test_harness.py`: tests for the device side against a stand-in verifier.

## Set up a campaign

On the device, in the verifier repository, with the verifier installed in its own environment:

```bash
inference-verifier start --no-launch --isolate-code \
  --repo <bare FlashRT pool> --base <exact base commit> \
  --shared-assets <directory with ASSETS.md, workload.json, measurement-protocol.json> \
  --workspace-root <campaign root> \
  --target-hardware <hardware id> --model-family <model id> \
  --mode guided --name <campaign name>
```

Make the shared-assets directory read-only before the campaign starts, so the pinned workload cannot change during it.

On the controller, write a configuration file. It holds machine paths, so keep it out of the repository (`hx.local.json` is ignored by git):

```json
{
  "host": "user@device",
  "workspace": "/abs/path/to/campaign",
  "verifier": "/abs/path/to/verifier-venv/bin/inference-verifier",
  "python": "/abs/path/to/verifier-venv/bin/python",
  "shim": "/abs/path/to/bin/hx_remote.py",
  "readable": ["/abs/path/to/shared-assets"]
}
```

Then:

```bash
HX_CONFIG=hx.local.json python3 harness/hx.py install
```

## Drive a campaign

One worker turn is: fetch the recovery packet, let the worker work, check whether it may stop.

```bash
python3 harness/hx.py session --source startup --new   # first turn; later turns use --source resume
# ... the worker works through hx.py and ends its turn ...
python3 harness/hx.py stop                              # exit 0: released; exit 10: blocked
```

`session` prints the verifier's recovery packet; give it to the worker at the start of the turn. `stop` prints the decision. When it is `block`, send the printed reason to the worker as the next turn's instruction and repeat. Add `--active` on repeated stop checks. The decision fails closed: an unreadable or missing reply from the verifier counts as `block`.

## Worker commands

```bash
python3 harness/hx.py run --desc "why" -- '<bash command>'            # runs in the campaign directory
python3 harness/hx.py run --detach --log logs/build.log -- '<command>' # long jobs; exit code lands in logs/build.log.exit
python3 harness/hx.py get <remote path> [local file]
python3 harness/hx.py put <local file> <remote path>
python3 harness/hx.py pull <remote dir> <local dir>
python3 harness/hx.py push <local dir> <remote dir>
```

Relative remote paths are resolved inside the campaign. `pull` and `push` skip `.git`, build output and binaries and never delete files on the device. Notes the verifier attaches to an action are printed after the command output, marked `[verifier]`.

## What the adapter refuses

`put`, `push` and `get` are confined: writes stay inside the campaign, reads through `get` stay inside the campaign and its shared assets. `run` refuses a short list of actions that would affect other users of a shared machine or leave the campaign boundary: sudo, power control, killing processes by name, GPU reset, `git push`, and downloads through curl, wget or the Hugging Face tools.

This is a guard against mistakes, not a sandbox. A command passed to `run` executes with the account's full permissions. On machines where unprivileged user namespaces are available, wrap the worker's shell in a filesystem sandbox instead.

## Limits

- Context compaction inside the worker is not visible to the driver, so the verifier's post-compaction recovery cannot fire at the moment it happens. The driver sends a fresh recovery packet at the start of every turn instead.
- Only actions that go through `hx.py` are recorded. File edits the worker makes in its local mirror are recorded when they are pushed.
- The verifier's `record` command exits with code 3 when the calling session left no event in the ledger. The adapter exports the session id to every command so that this check works.

## Tests

```bash
python3 -m unittest tests.test_harness -v
```
