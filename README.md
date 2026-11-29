# Ollama LAN Manager

A local control panel that runs **Ollama as a LAN model server** with every
configuration lever exposed: bind address, keep-alive, parallelism, KV-cache
quantisation, flash attention, GPU overhead, model pull/delete, per-model
load/unload levers, and a streaming playground.

## Run

```
ollama-manager.cmd        (or: .venv\Scripts\python app.py)
```

Then open http://127.0.0.1:8787. Point other devices on the LAN at
`http://<this-pc-ip>:11434` (shown on the Status and API tabs).

## Installed Windows app

Deployed copy: `D:\Applications\OllamaLANManager` (bundled runtime, launcher exe,
Start Menu shortcut **"Ollama LAN Manager"**). Launching it starts the panel server
windowless and opens the browser; launching again just reopens the panel. Both copies
share the same config/data at `D:\AppData\ollama-server-lan` — run one at a time.
Re-deploy after code changes with `deploy.cmd` (source of truth: this repo).

## What it manages

| Tab | What you can do |
|---|---|
| **Status** | Start / stop / restart the Ollama server, uptime, VRAM bar, LAN addresses. |
| **Server** | All `OLLAMA_*` environment levers + free-form extras; apply with one restart. |
| **Models** | List installed models, pull new ones (with progress), delete, details. |
| **Runner** | Load a model into VRAM with `keep_alive`, `num_ctx`, `num_gpu`; unload on demand. |
| **Playground** | Streaming chat with every request-level option (temperature, top-k/p, ctx, stop…). |
| **API / LAN** | Ready-to-copy endpoints: Ollama native + OpenAI-compatible `/v1`. |

## Files

- App config: `D:\AppData\ollama-server-lan\config.json` (all levers persist there)
- Runtime state: `D:\AppData\ollama-server-lan\state.json` (managed pid)

## Notes

- **Windows Firewall**: on the first LAN bind, Windows asks to allow
  `ollama.exe` — accept for private networks or LAN clients cannot connect.
- **External instance**: if Ollama was started by its own tray app, the panel
  shows it as *external*; either adopt it or let the panel stop it and run a
  managed server with your levers.
- Manager bind/token changes take effect after restarting the manager app.
- Model data is *not* moved automatically if you change `OLLAMA_MODELS` —
  move the `blobs`/`manifests` folders first or re-pull.
