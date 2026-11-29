# Model benchmarks — RTX 2080 Ti (11,264 MiB)

Measured on this machine, 2026-11-29, Ollama 0.40.19, requests through the manager
proxy (`/api/ollama/*`). Salted prompts; warm tok/s = median of 3 trials;
VRAM from `nvidia-smi` with the model resident (desktop baseline ≈ 1.5 GiB).

| Model | Download | VRAM @4K ctx | VRAM @8K ctx | Warm gen tok/s | Cold load | Notes |
|---|---|---|---|---|---|---|
| **gemma4:12b** | 8.02 GB | 10.25 GiB | 10.31 GiB | 52–60 | ~8 s | thinking (on by default, `think:false` supported), vision, tools |
| gemma3:4b (baseline) | 3.35 GB | 5.35 GiB | — | 106–122 | ~8 s | no thinking |

## Findings

- `gemma4:12b` fits **100% in VRAM** at 4K and 8K context (sliding-window attention keeps
  KV growth tiny) with ~0.9 GiB headroom on the desktop-loaded card.
- First real generation after load is slow (~10 tok/s once) while weights stage into VRAM —
  send one warm-up generate after loading; everything after is full speed.
- Ollama 0.40.19 `/api/ps` **misreports** gemma4 residency (1.15 GB) — use `nvidia-smi`.
- Thinking models burn `num_predict` on reasoning: with thinking on, `response` can come
  back empty and `done_reason: length`. Disable with `"think": false` (chat API) or cap
  higher.

## Tuned config (2026-11-29, current)

`OLLAMA_CONTEXT_LENGTH=16384`, `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q8_0`,
`OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_KEEP_ALIVE=-1`.

- gemma4:12b @16K: **10,200 / 11,264 MiB** (~1,060 MiB headroom), warm ~91 tok/s.
- f16 KV at 32K was 10,759 MiB (~500 MiB headroom) — q8_0 KV reclaims ~380 MiB.
- First generation after load is slow (~2–10 tok/s once) while weights stage; ignore it.

## qwen3.5:9b vs gemma4:12b @16K (2026-11-29, measured)

| | gemma4:12b (8.02 GB) | qwen3.5:9b (6.55 GB) |
|---|---|---|
| VRAM @16K ctx | 10,268 MiB | **8,241 MiB (−2.0 GiB)** |
| Warm gen tok/s | ~91 | 65.8–69.1 |
| Cold load | ~8 s | 19.5 s |
| Badges | thinking, tools, vision | thinking, tools, vision |

qwen3.5:9b sanity: clean one-sentence prose, correct math with visible thinking process.
Frees ~2 GiB of the card at 16K ctx for ~25% lower tok/s. Quality gap vs gemma4:12b not
benchmarked (no reachable head-to-head; tier guides put qwen3.5:9b top of the 8 GB tier,
gemma4:12b top of the 12 GB tier). Also unmeasured: gemma4:e4b-it-qat (6.1 GB),
ornith-1.5:9b (6.6 GB), bonsai-2:4b (1.6 GB).

## Not tested

bonsai-2:27b MoE (8.3 GB), qwen2.5-coder:14b (9.0 GB),
context >8K, parallel multi-client load. gpt-oss:20b (14 GB) does not fit this GPU.
