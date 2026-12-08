"""JSON-lines worker. This complete file runs with the selected device's interpreter."""

import base64
import contextlib
import importlib.util
import io
import json
import math
import os
import platform
import re
import sys
from collections import Counter
from pathlib import Path

PROTOCOL = sys.stdout
REQUIRES = {
    "search": (),
    "chat": ("torch", "transformers"),
    "vision": ("torch", "transformers", "PIL"),
    "classify": ("torch", "transformers", "PIL"),
    "diffusion": ("torch", "diffusers", "transformers", "PIL", "accelerate"),
    "video": (
        "torch",
        "diffusers",
        "transformers",
        "PIL",
        "accelerate",
        "sentencepiece",
    ),
}
GUIDE = [
    (
        "Connect to a remote device",
        "Open Devices and choose Add device. Select Remote SSH, then enter the SSH host alias and the Python interpreter path on the remote machine. Choose Check environment to test the connection. For a jump host, set ProxyJump in your local SSH config.",
    ),
    (
        "Load model weights",
        "Start a new deployment with a Hugging Face model ID or an absolute path to weights on the target device. Downloads need network access and disk space. To run offline, select Use only local weights or cached files.",
    ),
    (
        "Choose a Python environment",
        "In Devices, enter the path to a Python interpreter with PyTorch and the model dependencies installed. Automatic backend selection uses an available CUDA, ROCm or Apple MPS accelerator and falls back to the CPU.",
    ),
    (
        "Test and stop a service",
        "Open the deployment, enter a prompt or upload an image, then select Run test to see the output. Select Stop service to release the worker's memory. You can find the run and its logs in Deployments.",
    ),
]


def send(kind, **data):
    print(
        json.dumps(dict(type=kind, **data), ensure_ascii=True),
        file=PROTOCOL,
        flush=True,
    )


def probe(accelerators=True):
    packages = {
        name: importlib.util.find_spec(name) is not None
        for name in {p for deps in REQUIRES.values() for p in deps}
    }
    devices = {"cpu": platform.machine() or "CPU"}
    memory = {}
    if accelerators and packages["torch"]:
        import torch

        if torch.cuda.is_available():
            devices["rocm" if torch.version.hip else "cuda"] = (
                torch.cuda.get_device_name(0)
            )
            free, total = torch.cuda.mem_get_info()
            memory.update(accelerator_free=free, accelerator_total=total)
            if platform.system() == "Linux":
                with contextlib.suppress(OSError):
                    for line in Path("/proc/meminfo").read_text().splitlines():
                        if line.startswith("MemAvailable:"):
                            memory["host_available"] = int(line.split()[1]) * 1024
                            break
        if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
            devices["mps"] = "Apple Metal"
    return dict(
        system=platform.system(),
        arch=platform.machine(),
        python=platform.python_version(),
        packages=packages,
        devices=devices,
        memory=memory,
    )


def terms(value):
    stop_words = {
        "a",
        "an",
        "and",
        "do",
        "for",
        "how",
        "i",
        "in",
        "is",
        "of",
        "the",
        "to",
    }
    return Counter(
        word
        for word in re.findall(r"[a-z0-9]+", value.lower())
        if word not in stop_words
    )


def retrieve(text):
    query = terms(text)
    documents = [terms(" ".join((title, title, body))) for title, body in GUIDE]

    def score(vector):
        return sum(
            min(q, vector[word])
            * math.log(1 + len(GUIDE) / (1 + sum(word in d for d in documents)))
            for word, q in query.items()
        ) / math.sqrt(sum(vector.values()))

    index = max(range(len(GUIDE)), key=lambda i: score(documents[i]))
    if not score(documents[index]):
        return {
            "text": "No matching guide entry. Try searching for a device, weights or a service."
        }
    return {"text": GUIDE[index][0] + "\n\n" + GUIDE[index][1]}


def picture(data):
    from PIL import Image

    blob = base64.b64decode(data, validate=True)
    with Image.open(io.BytesIO(blob)) as im:
        if im.width * im.height > 16000000:
            raise ValueError("The image exceeds 16 megapixels.")
        return im.convert("RGB")


def load_model(config):
    adapter, source = config["adapter"], config["source"]
    if source.startswith("~/"):
        source = str(Path(source).expanduser())
    # The bundled search adapter needs only the Python standard library.
    info = probe(accelerators=adapter != "search")
    missing = [p for p in REQUIRES[adapter] if not info["packages"][p]]
    if missing:
        raise RuntimeError(
            "Missing packages in the selected Python environment: " + ", ".join(missing)
        )
    choices = info["devices"]
    target = config["target"]
    if target == "auto":
        target = next(
            (k for k in ("cuda", "rocm", "mps", "cpu") if k in choices), "cpu"
        )
    if target not in choices:
        raise ValueError(
            "This environment cannot use the selected compute backend: " + target
        )
    send("log", message=f"Compute device: {target} · {choices[target]}")
    if adapter == "search":
        return lambda req: retrieve(req["text"]), target
    import torch

    device = "cuda" if target == "rocm" else target
    dtype = torch.float32 if device == "cpu" else torch.float16
    opts = {"local_files_only": config["offline"]}
    send("log", message="Loading " + source)
    if adapter in ("chat", "vision"):
        if device == "cuda" and torch.cuda.is_bf16_supported():
            dtype = torch.bfloat16
        model_opts = dict(opts, torch_dtype=dtype)
        if info["packages"].get("accelerate"):
            model_opts["device_map"] = {"": device}
    if adapter in ("diffusion", "video"):
        from diffusers import DiffusionPipeline

        settings = config["generation"]
        options = dict(opts)
        if settings.get("wan_vae_fp32"):
            from diffusers import AutoencoderKLWan

            options["vae"] = AutoencoderKLWan.from_pretrained(
                source, subfolder="vae", torch_dtype=torch.float32, **opts
            )
        if (
            settings.get("prefer_bf16")
            and device == "cuda"
            and torch.cuda.is_bf16_supported()
        ):
            dtype = torch.bfloat16
        if settings.get("fp16_variant"):
            folder = Path(source)
            if not folder.is_dir() or any(
                (folder / "unet").glob("*.fp16*.safetensors")
            ):
                options["variant"] = "fp16"
        pipe = DiffusionPipeline.from_pretrained(
            source, torch_dtype=dtype, **options
        ).to(device)
        if settings.get("vae_tiling"):
            pipe.vae.enable_tiling()
            send("log", message="Video decoder uses spatial tiles.")
        pipe.set_progress_bar_config(disable=True)

        def infer(req):
            args = dict(
                width=settings["width"],
                height=settings["height"],
                guidance_scale=settings["guidance"],
                num_inference_steps=settings["steps"],
            )
            buf = io.BytesIO()
            if adapter == "video":
                frames = pipe(
                    req["text"],
                    num_frames=settings["frames"],
                    output_type="pil",
                    **args,
                ).frames[0]
                frames[0].save(
                    buf,
                    format="WEBP",
                    save_all=True,
                    append_images=frames[1:],
                    loop=0,
                    duration=round(1000 / settings["fps"]),
                    lossless=True,
                )
                return {
                    "animation": base64.b64encode(buf.getvalue()).decode("ascii"),
                    "frames": len(frames),
                    "fps": settings["fps"],
                }
            result = pipe(req["text"], **args)
            if any(getattr(result, "nsfw_content_detected", None) or []):
                raise ValueError("The model's safety checker filtered this image.")
            result.images[0].save(buf, format="PNG")
            return {"image": base64.b64encode(buf.getvalue()).decode("ascii")}

    elif adapter == "classify":
        from transformers import AutoImageProcessor, AutoModelForImageClassification

        processor = AutoImageProcessor.from_pretrained(source, **opts)
        model = (
            AutoModelForImageClassification.from_pretrained(source, **opts)
            .to(device)
            .eval()
        )

        def infer(req):
            inputs = processor(images=picture(req["image"]), return_tensors="pt").to(
                device
            )
            vals, ids = (
                model(**inputs)
                .logits[0]
                .softmax(-1)
                .topk(min(5, model.config.num_labels))
            )
            return {
                "labels": [
                    {"name": model.config.id2label[i], "score": v}
                    for i, v in zip(ids.tolist(), vals.tolist())
                ]
            }

    elif adapter == "vision":
        from transformers import AutoProcessor, AutoModelForImageTextToText

        processor = AutoProcessor.from_pretrained(source, **opts)
        model = (
            AutoModelForImageTextToText.from_pretrained(source, **model_opts)
            .to(device)
            .eval()
        )

        def infer(req):
            msgs = [
                {
                    "role": "user",
                    "content": [
                        {"type": "image"},
                        {"type": "text", "text": req["text"]},
                    ],
                }
            ]
            prompt = processor.apply_chat_template(
                msgs, tokenize=False, add_generation_prompt=True
            )
            inputs = processor(
                text=prompt, images=[picture(req["image"])], return_tensors="pt"
            ).to(device, dtype)
            output = model.generate(
                **inputs, max_new_tokens=req["limit"], do_sample=False
            )
            return {
                "text": processor.batch_decode(
                    output[:, inputs.input_ids.shape[1] :], skip_special_tokens=True
                )[0]
            }

    else:
        from transformers import AutoModelForCausalLM, AutoTokenizer

        tokenizer = AutoTokenizer.from_pretrained(source, **opts)
        model = (
            AutoModelForCausalLM.from_pretrained(source, **model_opts).to(device).eval()
        )

        def infer(req):
            prompt = tokenizer.apply_chat_template(
                [{"role": "user", "content": req["text"]}],
                tokenize=False,
                add_generation_prompt=True,
                enable_thinking=False,
            )
            inputs = tokenizer(
                prompt, return_tensors="pt", add_special_tokens=False
            ).to(device)
            ids = model.generate(**inputs, max_new_tokens=req["limit"], do_sample=False)
            return {
                "text": tokenizer.decode(
                    ids[0, inputs.input_ids.shape[1] :], skip_special_tokens=True
                )
            }

    return torch.inference_mode()(infer), target


def main():
    config = json.loads(sys.stdin.readline())
    if config.get("directory"):
        os.chdir(Path(config["directory"]).expanduser())
    if config["op"] == "probe":
        send("probe", info=probe())
        return
    infer, target = load_model(config)
    send("ready", target=target)
    for line in sys.stdin:
        try:
            send("result", output=infer(json.loads(line)))
        except Exception as exc:
            send("request_error", message=str(exc)[:1800])


if __name__ == "__main__":
    with contextlib.redirect_stdout(sys.stderr):
        try:
            main()
        except Exception as exc:
            send("error", message=f"{type(exc).__name__}: {exc}"[:2000])
            sys.exit(1)
