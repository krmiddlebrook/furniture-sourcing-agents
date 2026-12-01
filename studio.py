"""Local browser interface for the furniture sourcing agents."""

import argparse
import base64
import json
import re
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from uuid import uuid4

from sourcing.discovery import DEFAULT_CATALOG
from sourcing.flow import (
    comparison_job,
    comparison_report,
    json_text,
    publish,
    read_json,
    source_job,
    sourcing_report,
)
from sourcing.runtime import LocalModel

ROOT = Path(__file__).resolve().parent
SITE = ROOT / "docs"
CASES = ROOT / "runs" / "studio"
WORKER = Lock()
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/desk.js": ("desk.js", "text/javascript"),
    "/desk.css": ("desk.css", "text/css"),
    "/demo.json": ("demo.json", "application/json"),
}


def view(case, case_id, comparison=None):
    d = read_json(case / "dossier.json")
    image = (case / d["brief"]["reference"]).read_bytes()
    mime = "image/png" if image.startswith(b"\x89PNG") else "image/jpeg"
    return {
        "id": case_id,
        "brief": d["brief"],
        "matches": d["matches"],
        "reference": f"data:{mime};base64," + base64.b64encode(image).decode(),
        "drafts": {
            p.stem: p.read_text(encoding="utf-8") for p in (case / "rfqs").glob("*.txt")
        },
        "comparison": comparison,
        "warnings": d.get("warnings", []),
    }


def case_dir(key):
    if not isinstance(key, str) or not re.fullmatch("[a-f0-9]{32}", key):
        raise ValueError("Choose a saved local case.")
    return CASES / key


def new_case(data, model, router):
    brief = data["brief"]
    fields = {
        k: brief[k]
        for k in (
            "item",
            "material",
            "dimensions",
            "finish",
            "currency",
            "destination",
            "quantity",
            "target_landed_cost",
        )
        if k in brief
    }
    image = base64.b64decode(data["image"], validate=True)
    key = uuid4().hex
    path = case_dir(key)
    with TemporaryDirectory() as tmp:
        ref = Path(tmp) / "reference"
        ref.write_bytes(image)
        dossier, drafts, image = source_job(
            ref, DEFAULT_CATALOG, False, model, router, fields
        )
    files = {
        "dossier.json": json_text(dossier),
        "report.md": sourcing_report(dossier, drafts),
        dossier["brief"]["reference"]: image,
        **{f"rfqs/{k}.txt": v for k, v in drafts.items()},
    }
    publish(path / "sourcing", files)
    return view(path / "sourcing", key)


def new_comparison(data, model, router):
    case = case_dir(data["id"])
    comparison = comparison_job(
        read_json(case / "sourcing/dossier.json"),
        {"replies": data["replies"]},
        model,
        router,
    )
    path = publish(
        case / "comparisons" / uuid4().hex,
        {
            "comparison.json": json_text(comparison),
            "report.md": comparison_report(comparison),
        },
    )
    return {"comparison": comparison, "file": str(path.relative_to(ROOT) / "report.md")}


class Handler(BaseHTTPRequestHandler):
    def respond(self, status, body, mime="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def host_ok(self):
        return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

    def do_GET(self):
        if not self.host_ok():
            return self.respond(403, b"{}")
        if self.path == "/api/local":
            return self.respond(200, b'{"local":true}')
        if self.path in ASSETS:
            name, mime = ASSETS[self.path]
            return self.respond(200, (SITE / name).read_bytes(), mime)
        if re.fullmatch(r"/api/cases/[a-f0-9]{32}", self.path):
            key = self.path.rsplit("/", 1)[1]
            case = case_dir(key)
            if (case / "sourcing/dossier.json").is_file():
                reports = sorted(
                    (case / "comparisons").glob("*/comparison.json"),
                    key=lambda p: p.stat().st_mtime_ns,
                )
                return self.respond(
                    200,
                    json_text(
                        view(
                            case / "sourcing",
                            key,
                            read_json(reports[-1]) if reports else None,
                        )
                    ).encode(),
                )
        self.respond(404, b"{}")

    def do_POST(self):
        if (
            not self.host_ok()
            or self.headers.get("Origin")
            != f"http://127.0.0.1:{self.server.server_port}"
        ):
            return self.respond(403, b"{}")
        if self.path not in ("/api/source", "/api/compare"):
            return self.respond(404, b"{}")
        if self.headers.get_content_type() != "application/json":
            return self.respond(415, b"{}")
        if not WORKER.acquire(blocking=False):
            return self.respond(
                409,
                b'{"error":"A local run is in progress. Try again when it finishes."}',
            )
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 17 * 1024 * 1024:
                return self.respond(
                    413, b'{"error":"Use an image smaller than 12 MiB."}'
                )
            data = json.loads(self.rfile.read(size))
            run = new_case if self.path == "/api/source" else new_comparison
            result = run(data, LocalModel(), LocalModel(max_output=32))
            self.respond(200, json_text(result).encode())
        except (ValueError, KeyError, TypeError, OSError) as exc:
            self.respond(
                HTTPStatus.BAD_REQUEST, json_text({"error": str(exc)}).encode()
            )
        finally:
            WORKER.release()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--build-demo", action="store_true", help="Refresh the bundled public example."
    )
    args = parser.parse_args()
    if args.build_demo:
        example = ROOT / "example-output"
        demo = view(
            example / "sourcing",
            "demo",
            read_json(example / "comparison/comparison.json"),
        )
        (SITE / "demo.json").write_text(json_text(demo), encoding="utf-8")
        return
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        print(f"Open http://127.0.0.1:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
