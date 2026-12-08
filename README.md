# FlashRT Desk

Deploy a model on your computer or an SSH host, send it a test request, and inspect the worker logs from one window. The model runs on the device you choose. The workbench manages the connection and the worker's lifetime.

![FlashRT Desk overview with two completed deployments](docs/workbench.png)

## Run your first deployment

With Python 3.10 or later, run this command from the repository root. On macOS you can also double-click **Open FlashRT Desk.command**.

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
python -m pip install '.[generation]'  # SDXL Turbo image generation
```

Automatic selection uses CUDA, ROCm or Apple MPS when PyTorch detects an available accelerator, then falls back to the CPU. Selecting an unavailable backend explicitly produces an error. Text chat, visual question answering and image generation use single precision on the CPU and half precision on accelerators. Image classification uses the model's loaded precision. Each deployment runs one worker, accepts one inference request at a time and uses the first visible GPU by default.

### Connect through SSH

The workbench uses the local OpenSSH configuration, keys, agent and known hosts. Verify the host fingerprint in a terminal on the first connection. Confirm the following command succeeds without interaction, replacing the example alias with your own.

```sh
ssh -o BatchMode=yes lab-gpu true
```

For a jump host, configure `ProxyJump` for the target in `~/.ssh/config` and enter the final host alias in the workbench. The remote account needs Python 3.10 or later and the model's dependencies. Downloading weights uses that account's network access, cache and model permissions.

## Model presets

| Preset | Input and output | Adapter |
| --- | --- | --- |
| Qwen3-0.6B | Prompt → text answer | Transformers causal language model with a chat template |
| SmolVLM-500M-Instruct | Image and question → text answer | SmolVLM-compatible processor and vision-language model |
| SDXL Turbo | Prompt → 512 × 512 image | Diffusers text-to-image pipeline with Turbo sampling settings |
| ViT Base / 16 | Image → top five labels and scores | Transformers image classification |
| Desk Guide | Question → matching help entry | Built-in Python text retrieval |

Hardware checks have covered ViT image classification on Apple Silicon with MPS, Qwen3-0.6B text generation on a Linux RTX 5090 over SSH with CUDA, and Desk Guide on a CPU. AMD ROCm has a detection and execution path awaiting a hardware test. Full-weight SmolVLM and SDXL Turbo runs also await verification. The current model workers use Transformers or Diffusers directly.

## Extend the workbench

Use English for interface text, worker messages, sample prompts, documentation and test fixtures.

| What you are adding | What to change |
| --- | --- |
| A model compatible with an existing adapter | Choose **Model library → Import model** and specify the name, adapter and weights. Check the chat template, input processing, outputs and weight format. The SDXL Turbo preset uses two steps and zero guidance. Standard SDXL needs its own sampling settings. |
| A device using an existing backend | Register the device and its Python environment. Check that the driver, packages and available memory suit the model. Local and SSH devices run the same worker. |
| A different inference engine or model interface | Declare dependencies and implement loading and inference in `flashrt_desk/runner.py`. Add its preset in `catalog.json`. A new input or output type, such as video or robot actions, also needs request validation and a corresponding test form or output view. The same device, log and deployment infrastructure can serve FlashRT kernels, vLLM or SGLang adapters added later. |
| A compute backend | Implement detection, device mapping and precision selection in the worker. Register the backend in the service and the deployment selector. Verify a load, inference and stop cycle on actual hardware and check operator and weight-format support. |

### Repository layout

| Path | Responsibility |
| --- | --- |
| `flashrt_desk/static/` | Overview, model library, devices, deployment history and inference forms |
| `flashrt_desk/server.py` | Local HTTP API, request validation and static files |
| `flashrt_desk/service.py` | SQLite, deployment state, local and SSH workers, logs and request forwarding |
| `flashrt_desk/runner.py` | Device detection, model loading, inference and the JSON Lines worker protocol |
| `flashrt_desk/catalog.json` | Model presets |

### Local API

Send POST requests with `Content-Type: application/json` and `X-Desk-Client: 1`. Send an empty JSON object for actions that take no arguments.

| Method | Path | Operation |
| --- | --- | --- |
| GET | `/api/state` | List devices, models and deployments |
| POST | `/api/devices`, `/api/models` | Register a device or a model |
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

Set `CHROME_PATH` to use an existing Chrome executable or `PYTHON` to choose the workbench interpreter. The browser check deploys the offline example, runs inference, stops and redeploys it, imports a model, and checks the layout on a narrow screen. The overview screenshot comes from a running workbench. The compute-module illustration is described in the [asset notes](docs/assets.md).
