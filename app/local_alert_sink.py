from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock

from fastapi import FastAPI, HTTPException


app = FastAPI(title="Local alert capture - prototype only")
STORE = Path("/capture/alerts.jsonl")
LOCK = Lock()


@app.post("/{channel}", status_code=202)
def capture(channel: str, payload: dict):
    if channel not in {"data-quality", "ml"}:
        raise HTTPException(404, "Unknown local test channel")
    record = {
        "channel": channel,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "payload": payload,
    }
    with LOCK:
        STORE.parent.mkdir(parents=True, exist_ok=True)
        with STORE.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record) + "\n")
    return {"captured": True, "channel": channel}


@app.get("/alerts")
def alerts():
    with LOCK:
        return (
            [json.loads(line) for line in STORE.read_text().splitlines()]
            if STORE.exists()
            else []
        )


@app.get("/health")
def health():
    return {"status": "healthy", "mode": "local-capture"}
