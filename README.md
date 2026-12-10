# FlashRT Desk

Deploy a model on your computer or an SSH host, send it a test request, and inspect the worker logs from one window. The model runs on the device you choose. The workbench manages the connection and the worker's lifetime.

## Clone the repository

On the machine where you want to run the workbench, open a terminal in the folder where you keep projects. You need Git, Python 3.10 or later, and a GitHub account with access to this private repository. If Git prompts you, authenticate with that account.

```sh
git clone https://github.com/Junzhou-Chen/FlashRT-Desk.git
cd FlashRT-Desk
```

From this directory, run `python3 -m flashrt_desk` to open the web UI, or follow the [CLI quickstart](#cli-quickstart) to deploy from the command line. The built-in Desk Guide uses only the Python standard library. You can add a GPU server and its model weights later.

![FlashRT Desk deployment overview](docs/workbench.png)

[Web UI quickstart](https://junzhouchen.com/FlashRT-Desk/guide.html#browser) · [CLI quickstart](https://junzhouchen.com/FlashRT-Desk/guide.html#terminal) · [Model and hardware adaptation](https://junzhouchen.com/FlashRT-Desk/guide.html#adapt) · [Hardware results](https://junzhouchen.com/FlashRT-Desk/#models)

The controller runs on whichever machine starts the workbench. A device is an interpreter on that machine or on an SSH server. A model is a preset or an imported checkpoint. A deployment joins one model to one device, starts a worker and gives you a run ID. You can inspect the same run and send requests through either the web UI or the command-line interface (CLI).

Open **Resources → User guide** in the workbench for the bundled offline instructions. The same [guide in the repository](docs/guide.html) is published on the project site.

## Run your first deployment

After [cloning the repository](#clone-the-repository), start the workbench from the `FlashRT-Desk` directory. On macOS you can also double-click **Open FlashRT Desk.command** inside that folder.

```sh
python3 -m flashrt_desk
```

Your browser opens the [local workbench](http://127.0.0.1:7810).

1. In a new workspace, choose **Try Desk Guide**, then **Start deployment**. This offline example searches four built-in help entries using only the Python standard library.
2. When the status changes to **Running**, choose **Run test**. The default question asks how to connect a remote device. The answer should describe the SSH setup.
3. Choose **Stop service** to release the worker. The run and its logs remain under **Deployments**.

For a standalone desktop window, install the desktop extra in the workbench environment. The macOS native window has been tested through deployment and inference. Installing the package also provides the `flashrt-desk` command.

```sh
python3 -m pip install '.[desktop]'
python3 -m flashrt_desk --desktop
```

<a id="terminal-only-quick-start"></a>

### CLI quickstart

First [clone the repository and enter its directory](#clone-the-repository). Start the controller there and leave it running. To keep the controller, inference and outputs on a server, clone there and use two terminals on that server.

```sh
python3 -m flashrt_desk --no-browser
```

Open a second shell in the folder where you ran `git clone`, then enter `FlashRT-Desk` again. Both shells use the same checkout.

```sh
cd FlashRT-Desk
desk() { python3 -m flashrt_desk.cli "$@"; }
desk models
desk devices
run=$(desk deploy desk-guide --device local --target cpu)
desk ask "$run" --text "How do I connect to a remote device?"
desk status "$run"
desk stop "$run"
```

The first successful answer mentions SSH. The final command prints `stopped`. The `local` ID means the controller host. Use an SSH device ID to run on another computer. An installed package also provides `flashrt-ctl`. Use `flashrt-ctl --help` for commands and `flashrt-ctl deploy --help` for loading options.

### First GPU request over SSH

Run these commands in the second shell. Replace the host alias, target Python and target checkpoint path with real values. Register a given host/interpreter once. If it already exists, use the ID from `desk devices`. Add `--jump-host gateway` to the registration when needed.

```sh
gpu=$(desk add-device "Lab GPU" --host lab-gpu --python /srv/desk-env/bin/python)
desk probe "$gpu"
run=$(desk deploy qwen3-small --device "$gpu" --target cuda \
  --source /srv/models/Qwen3-0.6B --offline)
desk ask "$run" --text "What is two plus three?" --limit 32
desk stop "$run"
```

Check that the probe lists the intended backend under `devices`. On a machine with configured weight paths, omit `--source` to use its saved offline path. By default `deploy` waits for readiness and prints the ID to stdout. For a long load, use `--wait 0`, then `desk status ID`. Recover a forgotten ID with `desk runs`. For image questions add `--image photo.jpg`; for generated media use a fresh destination such as `--output sample.webp` for a video. Those files reside on the client running the command.

## Deploy a model on your hardware

1. Open **Devices → Add device**. Select a local Python environment or a remote SSH host. Enter the path to the Python interpreter that will load the model. Choose **Check environment** to inspect its operating system and the compute devices PyTorch can see.
2. In **Model library**, choose a model. Select a device and a compute backend. Enter a Hugging Face model ID or an absolute path to weights **on the target device**. For an offline run, select **Use only local weights or cached files**.
3. Choose **Start deployment**. The logs show which backend the worker selected and how far loading has progressed. When the service is running, enter a prompt or upload an image and choose **Run test**. If startup fails, the error stays in the deployment record. Choose **Redeploy** to edit the settings and try again.

The control service listens on the loopback interface. Requests to a remote worker travel over SSH. Weights and Python packages live on the machine that runs inference. SQLite stores device settings, deployment status and logs. The workbench passes test inputs and outputs through the request without saving them to the database. Closing the control process stops the services it manages. Reopen the workbench to inspect the history or redeploy.

### Prepare the Python environment

Browser mode uses only the Python standard library. For a model deployment, install a PyTorch build compatible with the target device and driver. If this repository is on the target machine, run the appropriate command with the **target interpreter**. You can also register an existing environment.

```sh
python -m pip install '.[text]'        # Text chat
python -m pip install '.[vision]'      # Visual question answering and image classification
python -m pip install '.[generation]'  # Image and short video generation
```

Automatic selection uses CUDA, ROCm or Apple MPS when PyTorch detects an available accelerator, then falls back to the CPU. Selecting an unavailable backend explicitly produces an error. Text and vision-language models use BF16 on CUDA devices that support it, FP16 on other accelerators and FP32 on the CPU. Generation presets select precision for their pipeline components. Image classification uses the model's loaded precision. Each deployment runs one worker, accepts one inference request at a time and uses the first visible GPU by default.

### Connect through SSH

The workbench uses the local OpenSSH configuration, keys, agent and known hosts. Verify the host fingerprint in a terminal on the first connection. Confirm the following command succeeds without interaction, replacing the example alias with your own.

```sh
ssh -o BatchMode=yes lab-gpu true
```

For a jump host, fill in **Jump host** when adding the SSH device, or use a target alias with `ProxyJump` in your local SSH config. With an explicit jump host and password authentication, open **SSH password sign-in** on the device card. Run the displayed command in a local terminal, enter the password there and leave that session open. The worker reuses the authenticated OpenSSH connection. Device records store the host, jump host and interpreter path. The workbench never asks for or stores an SSH password.

In **Devices → Settings**, set the worker directory on the device and choose the default destination for new deployments. Select a remote default to run inference on that machine. In **Model weights on this device**, enter existing checkpoint folders to preselect offline loading for each preset.

The environment check reports GPU free and total memory from the driver and available Linux host memory. On unified-memory machines such as DGX Spark these figures overlap. New deployments use the device's configured weight directory first, followed by the most recent successful deployment of that model on that device. **Redeploy** reuses the selected run's settings.

The remote account needs Python 3.10 or later and the model's dependencies. Downloading weights uses that account's network access, cache and model permissions.

## Model presets

| Preset | Input and output | Adapter |
| --- | --- | --- |
| Qwen3-0.6B, 4B, 14B and SmolLM2-1.7B-Instruct | Prompt → text answer | Transformers causal language model with a chat template |
| SmolVLM-500M-Instruct, Qwen3-VL-2B/8B-Instruct | Image and question → text answer | Transformers multimodal chat processor and vision-language model |
| SDXL Turbo | Prompt → 512 × 512 image | Diffusers text-to-image pipeline with Turbo sampling settings |
| DreamShaper 8, SSD-1B | Prompt → 512 × 512 or 1024 × 1024 image | Diffusers with model-specific resolution, steps and guidance |
| CogVideoX-2B, Wan2.1-T2V-1.3B, LTX-Video | Prompt → animated WebP (17 frames at 8 fps or 25 frames at 12 fps) | Diffusers video pipeline with model-specific geometry and precision |
| ViT Base / 16 | Image → top five labels and scores | Transformers image classification |
| Desk Guide | Question → matching help entry | Built-in Python text retrieval |

See the [DGX Spark and RTX 5090 results](https://junzhouchen.com/FlashRT-Desk/#models) for model-by-model load times, request times, outputs and retries. Earlier hardware checks also covered ViT image classification on Apple MPS and Desk Guide on CPU. AMD ROCm awaits a hardware test. Model workers use Transformers or Diffusers directly.

## Extend the workbench

Use English for interface text, worker messages, sample prompts, documentation and test fixtures.

**Importing a checkpoint** registers weights in the controller's SQLite workspace. A compatible fine-tune needs the expected tokenizer or processor, chat template, weight format and output shape. For example, to test a Qwen3 chat checkpoint on the GPU registered above:

```sh
model=$(desk import-model "My Qwen chat" --preset qwen3-small --source /srv/models/my-qwen-chat)
run=$(desk deploy "$model" --device "$gpu" --target cuda --offline)
desk ask "$run" --text "What is two plus three?"
desk stop "$run"
```

**Shipping a preset** makes a model available in every new workspace. For a compatible family, add its public metadata and model ID to `flashrt_desk/catalog.json`. For diffusion also copy a compatible generation profile and set its actual width, height, steps, guidance and video settings. Restart the controller to read the new catalog. Exercise loading, a known input and a different input, then stop the worker on the target device.

For example, add an object like this to the catalog array for a compatible instruction-tuned checkpoint. Choose a unique ID and replace the example source with a real repository. Device-specific weight paths belong in device settings.

```json
{
  "id": "lab-qwen-chat",
  "name": "Lab Qwen Chat",
  "author": "Lab",
  "kind": "Chat",
  "adapter": "chat",
  "source": "example-org/lab-qwen-chat",
  "group": "qwen",
  "mark": "Q",
  "description": "Answer text questions using the lab's Qwen chat checkpoint.",
  "example": "What is two plus three?"
}
```

The SSH worker is shipped as one self-contained Python file. If you add a loader in an adjacent module, also update worker delivery or package it in the target interpreter. A successful import on the controller alone will miss this failure on a fresh SSH host.

| What you are adding | What to change |
| --- | --- |
| A model compatible with an existing adapter | Choose **Model library → Import model** and specify the name, compatible preset and weights. The imported model inherits that preset's sampling and output settings. Check the chat template, input processing, outputs and weight format. The SDXL Turbo preset uses two steps and zero guidance. Standard SDXL needs its own sampling settings. |
| A device using an existing backend | Register the device and its Python environment. Check that the driver, packages and available memory suit the model. Local and SSH devices run the same worker. |
| A different inference engine or model interface | Declare dependencies and implement loading and inference in `flashrt_desk/runner.py`. Add its preset in `catalog.json`. A new input or output type, such as audio or robot actions, also needs request validation and a corresponding test form or output view. The same device, log and deployment infrastructure can serve FlashRT kernels, vLLM or SGLang adapters added later. |
| A compute backend | Implement detection, device mapping and precision selection in the worker. Register the backend in the service and the deployment selector. Verify a load, inference and stop cycle on actual hardware and check operator and weight-format support. |

When **both are new**, validate the model against its upstream reference on known hardware, validate the new backend with an existing model, then run the new pair. Reuse the model's fixtures. Record the checkpoint/processor revision, hardware architecture, driver/runtime, actual backend and dtype, sampling settings and observed quality. An unsupported operator or weight format belongs to that combination. A probe alone establishes device visibility. The [adaptation guide](https://junzhouchen.com/FlashRT-Desk/guide.html#adapt) works through a CUDA-to-ROCm example and specifies a proposed compatibility record for future releases.

### Repository layout

| Path | Responsibility |
| --- | --- |
| `flashrt_desk/static/` | Overview, model library, devices, deployment history and inference forms |
| `flashrt_desk/server.py` | Local HTTP API, request validation and static files |
| `flashrt_desk/cli.py` | Terminal client of the same local API |
| `flashrt_desk/service.py` | SQLite, deployment state, local and SSH workers, logs and request forwarding |
| `flashrt_desk/runner.py` | Device detection, model loading, inference and the JSON Lines worker protocol |
| `flashrt_desk/catalog.json` | Model presets |

### Local API

Send POST requests with `Content-Type: application/json` and `X-Desk-Client: 1`. Send an empty JSON object for actions that take no arguments.

| Method | Path | Operation |
| --- | --- | --- |
| GET | `/api/state` | List devices, models and deployments |
| POST | `/api/devices`, `/api/models` | Register a device or a model |
| POST | `/api/devices/{id}/settings` | Set the worker directory, model weight paths and default device |
| POST | `/api/devices/{id}/probe` | Check the device environment |
| POST | `/api/deployments` | Start a deployment |
| GET | `/api/deployments/{id}` | Read the status and logs |
| POST | `/api/deployments/{id}/infer` | Run inference and return the output and elapsed time |
| POST | `/api/deployments/{id}/stop` | Stop the worker |

Inference time measures the round trip between the workbench and its worker, including encoding, decoding and transport.

## Tests and workspace settings

```sh
python3 -m unittest discover -s tests -v
python3 -m flashrt_desk --no-browser --port 7811 --data /path/to/workspace
```

The default workspace is `~/.flashrt-desk/`. Service tests use temporary directories and cover duplicate deployments, worker startup failures, cancellation, history recovery, model registration and the local HTTP API.

To exercise the interface with Node.js and Playwright, run the following commands.

```sh
npm install --no-save --package-lock=false playwright
npx playwright install chromium
node tests/browser-smoke.cjs
```

Set `CHROME_PATH` to use an existing Chrome executable or `PYTHON` to choose the workbench interpreter. The browser check deploys the offline example, runs inference, stops and redeploys it, imports a model, and checks the layout on a narrow screen. The overview screenshot comes from a running workbench. The compute-module illustration is described in the [asset notes](ARTWORK.md).

### Test a real device

With a running workbench and Pillow in your test Python environment, use `tests/device_smoke.py` to start one worker, send a request, check its output and stop the worker before the next model. Get device and model IDs from `GET /api/state`. The optional source map is a local JSON object whose keys are model IDs and whose values are weight directories on the target device.

```sh
python tests/device_smoke.py --device DEVICE_ID --target cuda --offline \
  --source-map device-paths.json --results runs.jsonl --media samples \
  qwen3-small smolvlm sdxl-turbo cogvideox-2b
```

To keep the controller, test inputs, verification and model inference on a server, start the same command inside its SSH session with `--standalone` and omit `--device`. The test starts a temporary loopback workbench on that server and removes its temporary state on exit.

Chat receives a short arithmetic question. Visual question answering receives a red circle on a white background. For image classification, pass a labeled fixture with `--classification-image PHOTO --expected-label LABEL` to check the returned top five. Generation checks decode the returned media, verify the preset dimensions and reject near-constant frames. Animation checks also require the expected frame count and variation between frames. The harness records individual deployment outcomes. Quality and speed comparisons require separate benchmarks.
