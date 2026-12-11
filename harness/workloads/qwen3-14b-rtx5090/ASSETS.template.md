# Shared assets: Qwen3-14B on the RTX 5090

Everything listed here is already on this machine. Reuse it; do not download models, datasets or source trees. Everything outside the campaign directory is read-only for the campaign.

## Machine

- One NVIDIA GeForce RTX 5090 (32 GB, compute capability 12.0, SM120), Ubuntu 24.04, 32 CPU threads.
- The machine belongs to another person and is shared. Check `nvidia-smi` before any timed run. If another compute process is on the GPU, wait and re-check; never stop a process the campaign did not start.
- Take the GPU lock for every timed or profiled run: `flock <gpu-lock-file> <command>`.
- No sudo. No changes to system packages, drivers, or other users' files.

## Model

- Checkpoint (read-only): `<checkpoint-dir>`. It is the published Qwen/Qwen3-14B: eight `model-0000N-of-00008.safetensors` shards (bfloat16, 27.5 GiB in total), `config.json`, tokenizer files. Architecture from `config.json`: 40 layers, hidden size 5120, intermediate size 17408, 40 attention heads, 8 key-value heads, head dimension 128, vocabulary 151936, separate input and output embeddings, RoPE theta 1e6, RMSNorm eps 1e-6.
- Sibling directories `14b_nvfp4`, `14b_vllm4`, `14b_eagle_lowhit`, `lowhit_dflash`, `lowhit_dspark` and `redhat_eagle_lowhit` were produced by earlier, unrelated experiments with unknown calibration. They may be inspected, but they are not evidence and must not be used as delivered weights.
- The bfloat16 checkpoint needs about 27.5 GiB and the card has 32 GiB. The baseline and a candidate cannot be resident on the GPU together; plan every script so that one is released before the other is loaded. The host has 91 GB of RAM.

## Workload and measurement

- `workload.json` and `measurement-protocol.json` in this directory are pinned. Use them verbatim.
- Calibration uses only the `calibration` prompts. Timing, ground truth and the correctness gate use only the `evaluation` prompts.

## Python environment

- Interpreter for this campaign: `<campaign-env>/bin/python` (Python 3.10.19). It is a virtual environment that sees PyTorch 2.10.0+cu128 (CUDA 12.8 runtime), Transformers 4.53.3, safetensors 0.7.0, NumPy 2.2.6, pybind11 3.1.0, sentencepiece.
- Run Python with `PYTHONNOUSERSITE=1`.
- New packages may be installed only into this environment, only when the build or a test needs them, and each install is noted in the campaign docs. Do not change any other environment.
- Hugging Face access is offline: set `HF_HUB_OFFLINE=1` and load the model from the checkpoint path.

## Toolchain

- CUDA toolkit 13.1 at `/usr/local/cuda-13.1` (`nvcc`, `nsys`, `ncu`). The `nvcc` on the default PATH is CUDA 12.0 and is too old for SM120; use the 13.1 one.
- cmake 3.28, ninja, gcc and g++ on the default PATH.
- CUTLASS v4.4.2 source tree (read-only): `<cutlass-dir>`.

## FlashRT build recipe

The command below built FlashRT at the campaign's base commit on this machine on 2026-12-06, in another directory, for the pi0.5 and Motus pipelines. It has not been re-run for the Qwen targets; read the repository's install document and CMake options for the Qwen-specific switches.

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

- The campaign's `target/` is FlashRT at base commit `a007ef0f42cef4dca75fec1b9b5f217a561f088f`. It contains a Qwen3 frontend for RTX (`flash_rt/frontends/torch/qwen3_rtx.py`), a Qwen3-VL frontend, a Qwen3 4B latency benchmark (`benchmarks/qwen3_4b_latency.py`) and the kernel sources under `csrc/kernels/`.
- Other source trees on this machine (read-only, for reference only): `<reference-sources>/`.

## Caches

- Use directories inside the campaign for compiler, CUDA and framework caches (for example `cache/`).
