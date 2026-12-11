# Shared assets: SmolVLM-500M-Instruct on the RTX 5090

Everything listed here is already on this machine. Reuse it; do not download models, datasets or source trees. Everything outside the campaign directory is read-only for the campaign.

## Machine

- One NVIDIA GeForce RTX 5090 (32 GB, compute capability 12.0, SM120), Ubuntu 24.04, 32 CPU threads.
- The machine belongs to another person and is shared. Check `nvidia-smi` before any timed run. If another compute process is on the GPU, wait and re-check; never stop a process the campaign did not start.
- Take the GPU lock for every timed or profiled run: `flock <gpu-lock-file> <command>`.
- No sudo. No changes to system packages, drivers, or other users' files.

## Model

- Checkpoint (read-only): `<checkpoint-dir>`. It is the published HuggingFaceTB/SmolVLM-500M-Instruct: `model.safetensors` (bfloat16, 1.0 GB), `config.json`, `preprocessor_config.json`, `processor_config.json`, `chat_template.json`, tokenizer files; Hugging Face revision 753c1752602b5e739af7a7fa6947a635051897a3. Architecture from `config.json`: `Idefics3ForConditionalGeneration`. Language model (Llama architecture): 32 layers, hidden size 960, intermediate size 2560, 15 attention heads, 5 key-value heads, head dimension 64, vocabulary 49280, separate input and output embeddings, RoPE theta 1e5, RMSNorm eps 1e-5. Vision encoder (SigLIP style): 12 layers, hidden size 768, 12 heads, intermediate size 3072, patch 16, 512 x 512 tiles; a pixel-shuffle connector with scale factor 4.
- With the processor defaults (image splitting on) the 40 campaign images give prompts of 876 to 1141 tokens, almost all of them image tokens.

## Images

- Image directory (read-only): `<image-dir>`. It holds 40 JPEG images from the COCO 2017 validation split (images.cocodataset.org), with `manifest.json` giving each file's source, size and sha256. `workload.json` names which 8 are for evaluation and which 32 are for calibration.

## Workload and measurement

- `workload.json` and `measurement-protocol.json` in this directory are pinned. Use them verbatim.
- Calibration uses only the `calibration` images. Timing, ground truth and the correctness gate use only the `evaluation` images.

## Python environment

- Interpreter for this campaign: `<campaign-env>/bin/python` (Python 3.12.3). It is a virtual environment that sees PyTorch 2.13.0+cu130 (CUDA 13.0 runtime), Transformers 5.17.0, torchvision 0.28.0, safetensors 0.8.0, NumPy 2.3.5, Pillow 13.0.0 and pybind11 3.1.0.
- The baseline uses this Transformers version on purpose: on this machine Transformers 4.57.6 ran the same generation several times slower, so the newer official release is the stronger baseline.
- Run Python with `PYTHONNOUSERSITE=1`.
- The environment is shared with another campaign and has no pip. Do not install or change packages; if a package you need is missing, report it.
- Hugging Face access is offline: set `HF_HUB_OFFLINE=1` and load the model from the checkpoint path.

## Toolchain

- CUDA toolkit 13.1 at `/usr/local/cuda-13.1` (`nvcc`, `nsys`, `ncu`). The `nvcc` on the default PATH is CUDA 12.0 and is too old for SM120; use the 13.1 one.
- cmake 3.28, ninja, gcc and g++ on the default PATH.
- CUTLASS v4.4.2 source tree (read-only): `<cutlass-dir>`.

## FlashRT build recipe

The command below built FlashRT at the campaign's base commit on this machine on 2026-12-06, in another directory, for the pi0.5 and Motus pipelines, with a Python 3.10 interpreter. It has not been re-run with this campaign's Python 3.12 environment or for this model; read the repository's install document and CMake options for the model-specific switches.

```bash
export CUDA_HOME=/usr/local/cuda-13.1
export PATH="$CUDA_HOME/bin:$PATH" LD_LIBRARY_PATH="$CUDA_HOME/lib64:${LD_LIBRARY_PATH:-}"
export CUDACXX=$CUDA_HOME/bin/nvcc
cmake -G Ninja -S target -B build -DGPU_ARCH=120 \
  -DPython3_EXECUTABLE=<campaign-env>/bin/python \
  -DPYTHON_EXECUTABLE=<campaign-env>/bin/python \
  -DCMAKE_CUDA_COMPILER="$CUDACXX"
cmake --build build -j8
```

Keep the build directory inside the campaign and outside `target/`. Do not reuse the earlier build directory or its compiled extensions.

## Reference code

- The campaign's `target/` is FlashRT at base commit `a007ef0f42cef4dca75fec1b9b5f217a561f088f`. It has no SmolVLM or Idefics3 frontend. It does contain SigLIP-style vision kernels used by its pi0.5 pipelines (for example under `csrc/fused_fp4/` and `csrc/kernels/pi05/`) and Llama-style and Qwen3 language-model code under `flash_rt/`; read them before deciding what applies.
- Other source trees on this machine (read-only, for reference only): `<reference-sources>/`.

## Caches

- Use directories inside the campaign for compiler, CUDA and framework caches (for example `cache/`).
