"""Private, append-only run receipts with reproducible version identifiers."""

import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import ProxyHandler, build_opener
from uuid import uuid4


def file_hashes(files):
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}


def revision(root):
    r = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True
    )
    return r.stdout.strip() or "unknown"


def model_digest(name):
    with build_opener(ProxyHandler({})).open(
        "http://127.0.0.1:11434/api/tags", timeout=10
    ) as r:
        tags = json.load(r)["models"]
    for entry in tags:
        if entry["name"] in (name, name + ":latest"):
            return entry["digest"]
    raise ValueError(f"Install the requested local model: {name}")


def save_receipt(report, directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    p = directory / f"{stamp}-{uuid4().hex[:12]}.json"
    with p.open("x", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return p
