"""Ollama LAN Manager - local control panel that runs and configures Ollama for LAN serving.

Manages the ollama serve process itself (start / stop / restart) with a full set of
environment levers, exposes model management (pull / delete / details), model
load / unload with runner options, a streaming playground, and connection
info for LAN clients.

Run:  .venv/Scripts/python app.py          (binds per config.manager.bind)
"""

from __future__ import annotations

import ipaddress
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, AsyncIterator, Optional

import httpx
import psutil
import uvicorn
from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

APP_DIR = Path(__file__).resolve().parent
APP_NAME = "ollama-server-lan"

# Per-project storage policy: persistent data outside the source tree, on D:.
CONFIG_DIR = Path(os.environ.get("OLM_CONFIG_DIR", r"D:\AppData\ollama-server-lan"))
CONFIG_PATH = CONFIG_DIR / "config.json"
STATE_PATH = CONFIG_DIR / "state.json"

DEFAULT_CONFIG: dict[str, Any] = {
    "ollama_exe": r"C:\Users\gkuze\AppData\Local\Programs\Ollama\ollama.exe",
    "server": {
        "bind": "0.0.0.0:11434",            # OLLAMA_HOST
        "models_dir": "",                    # OLLAMA_MODELS ("" = Ollama default)
        "keep_alive": "5m",                  # OLLAMA_KEEP_ALIVE
        "num_parallel": "",                  # OLLAMA_NUM_PARALLEL
        "max_loaded_models": "",             # OLLAMA_MAX_LOADED_MODELS
        "flash_attention": "",               # OLLAMA_FLASH_ATTENTION  ("1" / "0" / "")
        "kv_cache_type": "",                 # OLLAMA_KV_CACHE_TYPE    (f16 / q8_0 / q4_0)
        "sched_spread": "",                  # OLLAMA_SCHED_SPREAD     ("1" / "0" / "")
        "gpu_overhead": "",                  # OLLAMA_GPU_OVERHEAD     (bytes)
        "max_queue": "",                     # OLLAMA_MAX_QUEUE
        "context_length": "",                # OLLAMA_CONTEXT_LENGTH
        "load_timeout": "",                  # OLLAMA_LOAD_TIMEOUT     (seconds)
        "origins": ["*"],                    # OLLAMA_ORIGINS
        "extra_env": {},                     # any other OLLAMA_* lever, free-form
    },
    "manager": {
        "bind": "127.0.0.1:8787",
        "token": "",
    },
    "runner_defaults": {
        "keep_alive": "10m",
        "num_ctx": 4096,
        "num_thread": "",
        "num_gpu": "",
    },
}

LEVER_TO_ENV = {
    "bind": "OLLAMA_HOST",
    "models_dir": "OLLAMA_MODELS",
    "keep_alive": "OLLAMA_KEEP_ALIVE",
    "num_parallel": "OLLAMA_NUM_PARALLEL",
    "max_loaded_models": "OLLAMA_MAX_LOADED_MODELS",
    "flash_attention": "OLLAMA_FLASH_ATTENTION",
    "kv_cache_type": "OLLAMA_KV_CACHE_TYPE",
    "sched_spread": "OLLAMA_SCHED_SPREAD",
    "gpu_overhead": "OLLAMA_GPU_OVERHEAD",
    "max_queue": "OLLAMA_MAX_QUEUE",
    "context_length": "OLLAMA_CONTEXT_LENGTH",
    "load_timeout": "OLLAMA_LOAD_TIMEOUT",
    "origins": "OLLAMA_ORIGINS",
}

app = FastAPI(title="Ollama LAN Manager", docs_url=None, redoc_url=None)


# --------------------------------------------------------------------------- config

def load_config() -> dict[str, Any]:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))  # deep copy
    if CONFIG_PATH.exists():
        try:
            stored = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            for section in ("server", "manager", "runner_defaults"):
                if isinstance(stored.get(section), dict):
                    cfg[section].update(stored[section])
            if stored.get("ollama_exe"):
                cfg["ollama_exe"] = stored["ollama_exe"]
        except (json.JSONDecodeError, OSError):
            pass  # fall back to defaults; next save repairs the file
    return cfg


def save_config(cfg: dict[str, Any]) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


CONFIG = load_config()


def ollama_base() -> str:
    """Base URL for talking to the local Ollama server. If the bind host is a
    specific interface IP (not 0.0.0.0/[::]), loopback is NOT listening — talk
    to the bound IP directly."""
    host, _, port = CONFIG["server"]["bind"].rpartition(":")
    if host in ("0.0.0.0", "::", ""):
        host = "127.0.0.1"
    return f"http://{host}:{port or 11434}"


def server_env() -> dict[str, str]:
    """Environment for spawning `ollama serve` from the current levers."""
    s = CONFIG["server"]
    env = dict(os.environ)
    env["OLLAMA_HOST"] = s["bind"]
    for key, env_name in LEVER_TO_ENV.items():
        if key == "bind":
            continue
        val = s.get(key)
        if val == "" or val is None:
            env.pop(env_name, None)
        elif isinstance(val, list):
            env[env_name] = ",".join(str(v) for v in val)
        else:
            env[env_name] = str(val)
    for k, v in (s.get("extra_env") or {}).items():
        if k.upper().startswith("OLLAMA_"):
            env[k.upper()] = str(v)
    return env


def env_preview() -> dict[str, str]:
    """Only the OLLAMA_* values that would be applied (for display)."""
    full = server_env()
    return {k: v for k, v in full.items() if k.startswith("OLLAMA_")}


# --------------------------------------------------------------------------- state / process

def load_state() -> dict[str, Any]:
    if STATE_PATH.exists():
        try:
            return json.loads(STATE_PATH.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pass
    return {"pid": None, "started_at": None}


def save_state(state: dict[str, Any]) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, indent=2), encoding="utf-8")


STATE = load_state()


def is_ollama_process(proc: psutil.Process) -> bool:
    return proc.info["name"] and proc.info["name"].lower() in ("ollama.exe", "ollama app.exe")


def find_ollama_processes() -> list[dict[str, Any]]:
    found = []
    for proc in psutil.process_iter(["pid", "name", "cmdline", "create_time"]):
        try:
            if is_ollama_process(proc):
                cmd = " ".join(proc.info["cmdline"] or [])
                found.append({
                    "pid": proc.info["pid"],
                    "name": proc.info["name"],
                    "cmdline": cmd,
                    "is_serve": "serve" in cmd,
                    "is_ours": proc.info["pid"] == STATE.get("pid"),
                    "started_at": proc.info["create_time"],
                })
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return found


def port_pid(port: int) -> Optional[int]:
    for conn in psutil.net_connections(kind="tcp"):
        if conn.status == psutil.CONN_LISTEN and conn.laddr.port == port and conn.pid:
            return conn.pid
    return None


def ollama_alive(timeout: float = 1.0) -> Optional[dict[str, Any]]:
    """Returns version info if Ollama answers on the configured port, else None."""
    try:
        r = httpx.get(f"{ollama_base()}/api/version", timeout=timeout)
        r.raise_for_status()
        return r.json()
    except Exception:
        return None


def wait_healthy(seconds: float = 30.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if ollama_alive(timeout=0.8):
            return True
        time.sleep(0.5)
    return False


def kill_ollama_processes() -> list[str]:
    """Stop every ollama serve/app process. Returns human-readable list."""
    killed = []
    for proc in find_ollama_processes():
        try:
            p = psutil.Process(proc["pid"])
            p.terminate()
            try:
                p.wait(timeout=5)
            except psutil.TimeoutExpired:
                p.kill()
            killed.append(f"{proc['name']} (pid {proc['pid']})")
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    if killed:
        STATE.update({"pid": None, "started_at": None})
        save_state(STATE)
    return killed


# --------------------------------------------------------------------------- lan helpers

def gpu_info() -> Optional[dict[str, Any]]:
    """Total/used VRAM via nvidia-smi (best effort)."""
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total,memory.used",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW)
        if out.returncode == 0 and out.stdout.strip():
            name, total, used = [p.strip() for p in out.stdout.strip().splitlines()[0].split(",")]
            return {"name": name, "total_mb": int(float(total)), "used_mb": int(float(used))}
    except Exception:
        pass
    return None


def lan_ips() -> list[str]:
    ips = []
    try:
        for addrs in psutil.net_if_addrs().values():
            for a in addrs:
                if a.family != socket.AF_INET:
                    continue
                ip = ipaddress.ip_address(a.address)
                # skip loopback and link-local (169.254.x APIPA) noise
                if not ip.is_loopback and not ip.is_link_local:
                    ips.append(a.address)
    except (OSError, ValueError):
        pass
    return ips


# --------------------------------------------------------------------------- auth

def check_auth(request: Request) -> None:
    token = CONFIG["manager"].get("token") or ""
    if not token:
        return
    supplied = request.headers.get("x-manager-token") or request.query_params.get("token") or ""
    if supplied != token:
        raise HTTPException(status_code=401, detail="Invalid or missing manager token")


# --------------------------------------------------------------------------- proxy helpers

async def proxy_stream(request: Request, method: str, path: str) -> StreamingResponse:
    body = await request.body() if method in ("POST", "PUT") else None
    url = f"{ollama_base()}{path}"
    if request.url.query:
        url += f"?{request.url.query}"

    client = httpx.AsyncClient(timeout=None)
    try:
        req = client.build_request(method, url, content=body,
                                   headers={"Content-Type": "application/json"})
        upstream = await client.send(req, stream=True)
    except httpx.ConnectError:
        await client.aclose()
        raise HTTPException(status_code=502, detail="Ollama server is not reachable")

    async def relay() -> AsyncIterator[bytes]:
        try:
            async for chunk in upstream.aiter_bytes():
                yield chunk
        finally:
            await upstream.aclose()
            await client.aclose()

    media = upstream.headers.get("content-type", "application/octet-stream")
    return StreamingResponse(relay(), status_code=upstream.status_code, media_type=media)


# --------------------------------------------------------------------------- routes: static + config

@app.get("/")
def index() -> FileResponse:
    return FileResponse(APP_DIR / "static" / "index.html")


@app.get("/api/config")
def get_config(request: Request):
    check_auth(request)
    return {"config": CONFIG, "env_preview": env_preview(),
            "config_path": str(CONFIG_PATH)}


@app.put("/api/config")
async def put_config(request: Request):
    check_auth(request)
    body = await request.json()
    cfg = CONFIG
    if isinstance(body.get("server"), dict):
        for k, v in body["server"].items():
            if k in cfg["server"]:
                cfg["server"][k] = v
    if isinstance(body.get("runner_defaults"), dict):
        for k, v in body["runner_defaults"].items():
            if k in cfg["runner_defaults"]:
                cfg["runner_defaults"][k] = v
    if isinstance(body.get("manager"), dict):
        for k in ("bind", "token"):
            if k in body["manager"]:
                cfg["manager"][k] = body["manager"][k]
    if isinstance(body.get("extra_env"), dict):
        cfg["server"]["extra_env"] = {
            str(k): str(v) for k, v in body["extra_env"].items()
            if k.upper().startswith("OLLAMA_")
        }
    save_config(cfg)
    return {"ok": True, "config": cfg, "env_preview": env_preview(),
            "note": "Server levers apply on next server start/restart. "
                    "Manager bind/token apply after restarting the manager."}


# --------------------------------------------------------------------------- routes: server control

@app.get("/api/status")
def status(request: Request):
    check_auth(request)
    alive = ollama_alive()
    procs = find_ollama_processes()
    managed = next((p for p in procs if p["is_ours"]), None)
    external = [p for p in procs if not p["is_ours"]]
    bind = CONFIG["server"]["bind"]
    port = bind.rsplit(":", 1)[-1] if ":" in bind else "11434"
    return {
        "ollama_reachable": alive is not None,
        "version": (alive or {}).get("version"),
        "managed": managed,
        "external": external,
        "bind": bind,
        "port": port,
        "lan_ips": lan_ips(),
        "gpu": gpu_info(),
        "config": CONFIG,
        "env_preview": env_preview(),
        "uptime_s": (time.time() - STATE["started_at"]) if STATE.get("started_at") and managed else None,
    }


@app.post("/api/server/start")
def server_start(request: Request, force: bool = False):
    check_auth(request)
    exe = Path(CONFIG["ollama_exe"])
    if not exe.exists():
        raise HTTPException(400, f"ollama.exe not found at {exe}")

    if ollama_alive(timeout=0.8):
        if not force:
            raise HTTPException(409, "Ollama is already running (not started by this app). "
                                     "Retry with force to stop it first, or use Restart.")
        kill_ollama_processes()
        time.sleep(1)

    env = server_env()
    flags = subprocess.CREATE_NO_WINDOW
    log = open(CONFIG_DIR / "ollama-serve.log", "ab")
    proc = subprocess.Popen([str(exe), "serve"], env=env, cwd=str(exe.parent),
                            stdout=log, stderr=subprocess.STDOUT,
                            creationflags=flags)
    STATE.update({"pid": proc.pid, "started_at": time.time()})
    save_state(STATE)
    if not wait_healthy(30):
        raise HTTPException(502, f"Started ollama (pid {proc.pid}) but it did not become "
                                 f"healthy within 30s. Likely causes: Windows Firewall prompt, "
                                 f"or the bind address '{CONFIG['server']['bind']}' is not an "
                                 f"IP that exists on this machine. See manager.log.")
    return {"ok": True, "pid": proc.pid}


@app.post("/api/server/stop")
def server_stop(request: Request):
    check_auth(request)
    killed = kill_ollama_processes()
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline and ollama_alive(timeout=0.5):
        time.sleep(0.3)
    return {"ok": True, "killed": killed}


@app.post("/api/server/restart")
def server_restart(request: Request):
    check_auth(request)
    kill_ollama_processes()
    time.sleep(1)
    return server_start(request, force=False)


@app.post("/api/server/adopt")
def server_adopt(request: Request):
    """Take note of an externally-started ollama serve as ours (best effort)."""
    check_auth(request)
    pid = port_pid(int(ollama_base().rsplit(":", 1)[-1]))
    if not pid:
        raise HTTPException(409, "Nothing is listening on the Ollama port")
    try:
        name = psutil.Process(pid).info["name"]
    except psutil.NoSuchProcess:
        raise HTTPException(409, "Listener process disappeared")
    if "ollama" not in (name or "").lower():
        raise HTTPException(409, f"Port is held by {name}, not Ollama")
    STATE.update({"pid": pid, "started_at": time.time()})
    save_state(STATE)
    return {"ok": True, "pid": pid}


# --------------------------------------------------------------------------- routes: ollama proxy

def _ollama_sync(method: str, path: str, body: Optional[dict] = None, timeout: float = 120):
    r = httpx.request(method, f"{ollama_base()}{path}",
                      content=json.dumps(body).encode() if body is not None else None,
                      headers={"Content-Type": "application/json"}, timeout=timeout)
    try:
        return r.json()
    except ValueError:
        return {}


def _resident() -> list[str]:
    try:
        return [m["name"] for m in _ollama_sync("GET", "/api/ps").get("models", [])]
    except (httpx.HTTPError, ValueError):
        return []


@app.post("/api/load")
def api_load(request: Request, body: dict = Body(...)):
    """Deterministic model load: unload others, confirm VRAM drained, load, verify resident.

    Sync def -> runs in FastAPI's threadpool, so the sleeps don't block the event loop.
    """
    check_auth(request)
    model = body.get("model")
    if not model:
        raise HTTPException(400, "model required")
    # Ollama rejects "-1"/"0" as strings (400): they must be numbers. Duration
    # strings like "10m" stay strings.
    keep = body.get("keep_alive") or "10m"
    if isinstance(keep, str) and keep.lstrip("-").isdigit():
        keep = int(keep)
    opts = {k: v for k, v in (body.get("options") or {}).items() if v not in ("", None)}

    # 1) release everything else (retry: release is not idempotent under concurrency)
    for _ in range(3):
        others = [m for m in _resident() if m != model]
        if not others:
            break
        for name in others:
            _ollama_sync("POST", "/api/generate", {"model": name, "keep_alive": 0})
        time.sleep(1.5)

    # 2) confirm a drained slot (nothing else holding VRAM)
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if all(m == model for m in _resident()):
            break
        time.sleep(0.5)

    # 3) preload target. Even if our HTTP call gives up (slow disk), the load
    # continues server-side — the verify loop below is the source of truth.
    if ollama_alive(1.0):
        try:
            r = _ollama_sync("POST", "/api/generate",
                             {"model": model, "keep_alive": keep, "prompt": "",
                              "stream": False, "options": opts}, timeout=180)
            if isinstance(r, dict) and r.get("error"):
                raise HTTPException(502, f"Ollama rejected the load: {r['error']}")
        except httpx.HTTPError:
            pass

    # 4) verify resident
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        if model in _resident():
            return {"ok": True, "model": model, "resident": _resident(),
                    "gpu": gpu_info()}
        time.sleep(1)
    raise HTTPException(502, f"{model} did not become resident within 120s — "
                             f"see ollama-serve.log in {CONFIG_DIR}")


@app.post("/api/unload")
def api_unload(request: Request, body: dict = Body(...)):
    """Release one model; release is not idempotent under concurrency -> retry + verify."""
    check_auth(request)
    model = body.get("model")
    if not model:
        raise HTTPException(400, "model required")
    for _ in range(3):
        if model not in _resident():
            return {"ok": True, "model": model, "resident": _resident()}
        _ollama_sync("POST", "/api/generate", {"model": model, "keep_alive": 0})
        time.sleep(1.5)
    if model in _resident():
        raise HTTPException(502, f"{model} still resident after 3 unload attempts")
    return {"ok": True, "model": model, "resident": _resident()}


# --------------------------------------------------------------------------- routes: ollama proxy

@app.api_route("/api/ollama/{path:path}", methods=["GET", "POST", "DELETE"])
async def ollama_proxy(path: str, request: Request):
    check_auth(request)
    return await proxy_stream(request, request.method, f"/{path}")


# --------------------------------------------------------------------------- main

def main() -> None:
    # Running windowless via pythonw.exe: sys.stdout/stderr are None and any
    # write (banner, uvicorn logs) would crash the app. Redirect as TEXT
    # (binary mode would make print()/logging raise TypeError and die silently).
    if sys.stdout is None or sys.stderr is None:
        logh = open(CONFIG_DIR / "manager.log", "a", encoding="utf-8", errors="replace")
        sys.stdout = logh
        sys.stderr = logh
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    bind = CONFIG["manager"]["bind"]
    host, _, port = bind.rpartition(":")
    print(f"Ollama LAN Manager  ->  http://{bind}   (config: {CONFIG_PATH})")
    uvicorn.run(app, host=host or "127.0.0.1", port=int(port or 8787), log_level="warning")


if __name__ == "__main__":
    main()
