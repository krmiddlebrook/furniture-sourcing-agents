#!/usr/bin/env python3
"""Run local furniture sourcing and quote-comparison agents."""

import argparse
from datetime import datetime
from pathlib import Path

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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest="task")
    source = commands.add_parser(
        "source",
        help="Read a brief and image, identify factory leads and prepare RFQs.",
    )
    source.add_argument(
        "brief",
        type=Path,
        help="Brief JSON, or a PNG/JPEG reference with the flags below.",
    )
    source.add_argument("--dimensions", help="Width, depth, height and unit.")
    source.add_argument("--finish")
    source.add_argument("--quantity", type=int)
    source.add_argument(
        "--target-landed-cost", type=str, help="Buyer's delivered budget per unit."
    )
    source.add_argument("--currency", help="Default USD")
    source.add_argument("--destination", help="Delivery city and postal code")
    source.add_argument("--material")
    source.add_argument("--item", help="Optional buyer description")
    source.add_argument(
        "--catalog",
        type=Path,
        default=DEFAULT_CATALOG,
        help="Local JSON supplier evidence.",
    )
    source.add_argument(
        "--web",
        action="store_true",
        help="Search with Brave or bdata and read up to three supplier pages. A failed call is retried once.",
    )
    source.add_argument(
        "--url",
        action="append",
        default=[],
        help="Read a known public supplier page. Up to three URLs; no search key required.",
    )
    compare = commands.add_parser(
        "compare",
        help="Compare English, Chinese or structured replies to a sourced brief.",
    )
    compare.add_argument("case", type=Path, help="Case directory or dossier.json")
    compare.add_argument(
        "replies", type=Path, nargs="?", help="Reply JSON; see examples/replies.json."
    )
    compare.add_argument(
        "--reply",
        action="append",
        default=[],
        metavar="ID=FILE",
        help="Plain-text reply from a shortlisted supplier; repeat as needed.",
    )
    for cmd in (source, compare):
        cmd.add_argument(
            "--out",
            type=Path,
            help="New output directory (defaults to a timestamped runs/ directory).",
        )
        cmd.add_argument(
            "--model",
            default="qwen3.5:4b",
            help="Installed local Ollama vision/language model.",
        )
        cmd.add_argument(
            "--router-model", default="qwen3.5:4b", help="Small local routing model."
        )
    args = parser.parse_args()
    out = args.out or Path("runs") / (
        args.task + "-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    )
    model, router = LocalModel(args.model), LocalModel(args.router_model, max_output=32)
    try:
        if out.exists():
            raise ValueError(f"Choose a new output directory: {out}")
        if args.task == "source":
            options = {
                k: getattr(args, k)
                for k in (
                    "dimensions",
                    "finish",
                    "quantity",
                    "target_landed_cost",
                    "currency",
                    "destination",
                    "material",
                    "item",
                )
                if getattr(args, k) is not None
            }
            if args.brief.suffix.lower() == ".json" and options:
                raise ValueError(
                    "Use brief fields in the JSON or pass an image with flags."
                )
            supplied = None if args.brief.suffix.lower() == ".json" else options
            d, drafts, image = source_job(
                args.brief, args.catalog, args.web, model, router, supplied, args.url
            )
            files = {
                "dossier.json": json_text(d),
                "report.md": sourcing_report(d, drafts),
                d["brief"]["reference"]: image,
            }
            files.update({f"rfqs/{k}.txt": v for k, v in drafts.items()})
        else:
            path = args.case / "dossier.json" if args.case.is_dir() else args.case
            if bool(args.replies) == bool(args.reply):
                raise ValueError(
                    "Supply a replies JSON file or one or more --reply ID=FILE arguments."
                )
            if args.replies:
                data = read_json(args.replies)
            else:
                items = []
                for arg in args.reply:
                    key, sep, name = arg.partition("=")
                    if not sep or not key or not name:
                        raise ValueError("Use --reply SUPPLIER_ID=reply.txt")
                    items.append(
                        {"id": key, "body": Path(name).read_text(encoding="utf-8")}
                    )
                data = {"replies": items}
            c = comparison_job(read_json(path), data, model, router)
            files = {"comparison.json": json_text(c), "report.md": comparison_report(c)}
        print(publish(out, files) / "report.md")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"Could not finish {args.task}: {exc}\n")


if __name__ == "__main__":
    main()
