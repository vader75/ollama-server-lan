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

`OLLAMA_CONTEXT_LENGTH=32768`, `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q8_0`,
`OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_KEEP_ALIVE=-1`.

- gemma4:12b @32K: **10,377 / 11,264 MiB** (~890 MiB headroom), warm 51.5–58.3 tok/s,
  prefill 494–552 tok/s — speed unchanged vs f16 KV, prefill better.
- f16 KV at 32K was 10,759 MiB (~500 MiB headroom) — q8_0 KV reclaims ~380 MiB.
- First generation after load is slow (~2–10 tok/s once) while weights stage; ignore it.

## Not tested

qwen3.5:9b (6.6 GB), bonsai-2:27b MoE (8.3 GB), qwen2.5-coder:14b (9.0 GB),
context >8K, parallel multi-client load. gpt-oss:20b (14 GB) does not fit this GPU.
