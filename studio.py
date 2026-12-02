"""Local browser interface for the furniture sourcing agents."""

import argparse
import base64
import json
import re
from hashlib import sha256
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
from sourcing.research import partner_disclosure
from sourcing.runtime import LocalModel

ROOT = Path(__file__).resolve().parent
SITE = ROOT / "docs"
CASES = ROOT / "runs" / "studio"
WORKER = Lock()
ASSETS = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/tour.js": ("tour.js", "text/javascript"),
    "/tour.mp4": ("tour.mp4", "video/mp4"),
    "/tour-frames.jpg": ("tour-frames.jpg", "image/jpeg"),
    "/welcome.mp3": ("welcome.mp3", "audio/mpeg"),
    "/desk.js": ("desk.js", "text/javascript"),
    "/desk.css": ("desk.css", "text/css"),
    "/demo.json": ("demo.json", "application/json"),
}


FINISH_CHOICES = {"pending", "accepted", "sample", "approved", "excluded"}


def finish_review(case, dossier, comparisons, *, load_decisions=True):
    exceptions = {
        m["id"]: {**m["partner_finish"], "source": "Supplier website"}
        for m in dossier["matches"]
        if m["status"] == "manufacturer lead" and m.get("partner_finish")
    }
    for comparison in comparisons:
        for row in comparison["rows"]:
            excerpt = partner_disclosure(row.get("original_reply"))
            if excerpt:
                exceptions[row["id"]] = {
                    "excerpt": excerpt,
                    "source": "Simulated supplier reply"
                    if comparison.get("simulation")
                    else "Supplier reply",
                }
    saved = case.parent / "finish-decisions.json"
    decisions = read_json(saved) if load_decisions and saved.is_file() else {}
    for supplier, item in exceptions.items():
        basis = [
            supplier,
            dossier["brief"]["finish"],
            item["excerpt"],
            item.get("url"),
            item["source"],
        ]
        item["basis"] = sha256(
            json.dumps(basis, ensure_ascii=False).encode()
        ).hexdigest()
        decision = decisions.get(supplier, {})
        if decision.get("basis") == item["basis"]:
            item["decision"] = decision
    return exceptions


def comparison_files(case):
    return sorted(
        (case.parent / "comparisons").glob("*/comparison.json"),
        key=lambda p: p.stat().st_mtime_ns,
    )


def save_finish_decision(data):
    case = case_dir(data["id"]) / "sourcing"
    exceptions = finish_review(
        case, read_json(case / "dossier.json"), map(read_json, comparison_files(case))
    )
    supplier = data["supplier"]
    item = exceptions.get(supplier)
    if not item or item["basis"] != data["basis"]:
        raise ValueError(
            "The supplier evidence has changed. Reload this case to review it."
        )
    choice, note = data["choice"], data.get("note", "")
    if choice not in FINISH_CHOICES or not isinstance(note, str) or len(note) > 500:
        raise ValueError(
            "Choose a finishing decision and keep the reason under 501 characters."
        )
    if choice == "approved" and item.get("decision", {}).get("choice") not in {
        "sample",
        "approved",
    }:
        raise ValueError("Require a sample before recording its approval.")
    decision = {"basis": item["basis"], "choice": choice, "note": note.strip()}
    path = case.parent / "finish-decisions.json"
    saved = read_json(path) if path.exists() else {}
    saved[supplier] = decision
    with TemporaryDirectory(dir=case.parent) as tmp:
        stage = Path(tmp) / path.name
        stage.write_text(json_text(saved), encoding="utf-8")
        stage.replace(path)
    return {"decision": decision}


def view(case, case_id, comparison=None, history=()):
    d = read_json(case / "dossier.json")
    image = (case / d["brief"]["reference"]).read_bytes()
    mime = "image/png" if image.startswith(b"\x89PNG") else "image/jpeg"
    return {
        "id": case_id,
        "source_stages": list(
            dict.fromkeys(
                event["agent"] for event in d.get("trace", []) if event.get("ok")
            )
        ),
        "product": d.get("visual", {}).get("product", ""),
        "brief": d["brief"],
        "matches": d["matches"],
        "reference": f"data:{mime};base64," + base64.b64encode(image).decode(),
        "drafts": {
            p.stem: p.read_text(encoding="utf-8") for p in (case / "rfqs").glob("*.txt")
        },
        "comparison": comparison,
        "finish_review": finish_review(
            case,
            d,
            [*history, *([comparison] if comparison else [])],
            load_decisions=case_id != "demo",
        ),
        "warnings": d.get("warnings", []),
    }


def case_dir(key):
    if not isinstance(key, str) or not re.fullmatch("[a-f0-9]{32}", key):
        raise ValueError("Choose a saved local case.")
    return CASES / key


def new_case(data, model, router, *, progress=None):
    web = data.get("web", False)
    if type(web) is not bool:
        raise ValueError("Choose whether to enable live supplier research.")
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
            ref,
            DEFAULT_CATALOG,
            web,
            model,
            router,
            fields,
            progress=progress,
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
    review = finish_review(
        case / "sourcing",
        read_json(case / "sourcing/dossier.json"),
        map(read_json, comparison_files(case / "sourcing")),
    )
    return {
        "comparison": comparison,
        "finish_review": review,
        "file": str(path.relative_to(ROOT) / "report.md"),
    }


class Handler(BaseHTTPRequestHandler):
    def respond(self, status, body, mime="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def stream_source(self, data):
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

        def emit(event):
            self.wfile.write((json.dumps(event, ensure_ascii=False) + "\n").encode())
            self.wfile.flush()

        try:
            case = new_case(
                data,
                LocalModel(),
                LocalModel(max_output=32),
                progress=lambda stage: emit({"stage": stage}),
            )
            emit({"case": case})
        except (BrokenPipeError, ConnectionResetError):
            return
        except (ValueError, KeyError, TypeError, OSError) as exc:
            try:
                emit({"error": str(exc)})
            except (BrokenPipeError, ConnectionResetError):
                pass

    def host_ok(self):
        return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

    def do_GET(self):
        if not self.host_ok():
            return self.respond(403, b"{}")
        if self.path == "/api/local":
            return self.respond(200, b'{"local":true}')
        asset_path = self.path.partition("?")[0]
        if asset_path in ASSETS:
            name, mime = ASSETS[asset_path]
            return self.respond(200, (SITE / name).read_bytes(), mime)
        if re.fullmatch(r"/api/cases/[a-f0-9]{32}", self.path):
            key = self.path.rsplit("/", 1)[1]
            case = case_dir(key)
            if (case / "sourcing/dossier.json").is_file():
                reports = comparison_files(case / "sourcing")
                return self.respond(
                    200,
                    json_text(
                        view(
                            case / "sourcing",
                            key,
                            read_json(reports[-1]) if reports else None,
                            map(read_json, reports[:-1]),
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
        if self.path not in ("/api/source", "/api/compare", "/api/finish"):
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
            if (
                self.path == "/api/source"
                and self.headers.get("Accept") == "application/x-ndjson"
            ):
                return self.stream_source(data)
            if self.path == "/api/finish":
                result = save_finish_decision(data)
            else:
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
