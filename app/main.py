from __future__ import annotations

import argparse
import sys

from app.config import ConfigError, load_config
from app.orchestrator import ReviewOrchestrator


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="review", description="Code review assistant CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    for name in ("collect", "first-pass", "source-pass", "blind-review", "merge", "export", "all"):
        subparser = subparsers.add_parser(name)
        subparser.add_argument("--config", required=True, help="Path to review_config.yaml")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        config = load_config(args.config)
        orchestrator = ReviewOrchestrator(config)
        command = args.command.replace("-", "_")
        if command == "all":
            orchestrator.run_all()
        elif command == "collect":
            orchestrator.run_collection()
        elif command == "first_pass":
            orchestrator.run_first_ai_review()
        elif command == "source_pass":
            orchestrator.run_source_recheck()
        elif command == "blind_review":
            orchestrator.run_blind_reviews()
        elif command == "merge":
            orchestrator.run_merge()
        elif command == "export":
            orchestrator.run_export()
        else:
            parser.error(f"Unsupported command: {args.command}")
    except ConfigError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - CLI should surface failure.
        print(f"Execution failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
