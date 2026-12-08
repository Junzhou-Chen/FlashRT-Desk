"""JSON-lines worker. This complete file runs with the selected device's interpreter."""

import base64
import contextlib
import importlib.util
import io
import json
import math
import platform
import re
import sys
from collections import Counter

PROTOCOL = sys.stdout
REQUIRES = {
    "search": (),
    "chat": ("torch", "transformers"),
    "vision": ("torch", "transformers", "PIL"),
    "classify": ("torch", "transformers", "PIL"),
    "diffusion": ("torch", "diffusers", "transformers", "PIL", "accelerate"),
}
GUIDE = [
    (
        "连接远程设备",
        "在设备管理中添加 SSH 设备。填写本机可用的 SSH 主机别名和远端 Python 路径，点击检测环境。跳板机可以在 SSH 配置中通过 ProxyJump 设置。",
    ),
    (
        "准备模型权重",
        "新建部署时可填写 Hugging Face 模型标识或设备上的模型绝对路径。首次从模型库加载需要网络和可用磁盘，也可以启用仅使用本地缓存。",
    ),
    (
        "选择运行环境",
        "在设备管理中填写已经安装 PyTorch 和模型依赖的 Python 解释器。自动模式优先使用可用的 CUDA、ROCm 或 Apple MPS，最后使用 CPU。",
    ),
    (
        "验证和停止服务",
        "打开部署详情，在测试推理中提交输入并查看输出。在详情中停止服务可以释放该进程占用的内存。部署记录和日志会保留。",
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
    if accelerators and packages["torch"]:
        import torch

        if torch.cuda.is_available():
            devices["rocm" if torch.version.hip else "cuda"] = (
                torch.cuda.get_device_name(0)
            )
        if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
            devices["mps"] = "Apple Metal"
    return dict(
        system=platform.system(),
        arch=platform.machine(),
        python=platform.python_version(),
        packages=packages,
        devices=devices,
    )


def terms(value):
    text = value.lower()
    return Counter(
        re.findall(r"[a-z0-9]+|[\u3400-\u9fff]", text)
        + re.findall(r"(?=([\u3400-\u9fff]{2}))", text)
    )


def retrieve(text):
    query = terms(text)
    documents = [terms(title + title + body) for title, body in GUIDE]

    def score(vector):
        return sum(
            min(q, vector[word])
            * math.log(1 + len(GUIDE) / (1 + sum(word in d for d in documents)))
            for word, q in query.items()
        ) / math.sqrt(sum(vector.values()))

    index = max(range(len(GUIDE)), key=lambda i: score(documents[i]))
    if not score(documents[index]):
        return {"text": "指南中没有匹配条目。可以尝试搜索设备、权重或服务。"}
    return {"text": GUIDE[index][0] + "\n\n" + GUIDE[index][1]}


def picture(data):
    from PIL import Image

    blob = base64.b64decode(data, validate=True)
    with Image.open(io.BytesIO(blob)) as im:
        if im.width * im.height > 16000000:
            raise ValueError("图片超过 1600 万像素")
        return im.convert("RGB")


def load_model(config):
    adapter, source = config["adapter"], config["source"]
    # The bundled search adapter needs only the Python standard library.
    info = probe(accelerators=adapter != "search")
    missing = [p for p in REQUIRES[adapter] if not info["packages"][p]]
    if missing:
        raise RuntimeError("所选 Python 环境缺少 " + ", ".join(missing))
    choices = info["devices"]
    target = config["target"]
    if target == "auto":
        target = next(
            (k for k in ("cuda", "rocm", "mps", "cpu") if k in choices), "cpu"
        )
    if target not in choices:
        raise ValueError("运行环境中不可用的计算设备：" + target)
    send("log", message=f"计算设备：{target} · {choices[target]}")
    if adapter == "search":
        return lambda req: retrieve(req["text"]), target
    import torch

    device = "cuda" if target == "rocm" else target
    dtype = torch.float32 if device == "cpu" else torch.float16
    opts = {"local_files_only": config["offline"]}
    send("log", message="正在加载 " + source)
    if adapter == "diffusion":
        from diffusers import AutoPipelineForText2Image

        pipe = AutoPipelineForText2Image.from_pretrained(
            source, torch_dtype=dtype, **opts
        ).to(device)

        def infer(req):
            result = pipe(
                req["text"],
                guidance_scale=0.0,
                num_inference_steps=2,
                height=512,
                width=512,
            ).images[0]
            buf = io.BytesIO()
            result.save(buf, format="PNG")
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
            AutoModelForImageTextToText.from_pretrained(
                source, torch_dtype=dtype, **opts
            )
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
            AutoModelForCausalLM.from_pretrained(source, torch_dtype=dtype, **opts)
            .to(device)
            .eval()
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
