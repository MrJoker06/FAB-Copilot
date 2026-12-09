"""Command-line entry point for offline runtime storage separation."""

import argparse
import json
from pathlib import Path

from .database import separate_runtime_storage


def add_separation_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--knowledge", type=Path, required=True)
    parser.add_argument("--agent", type=Path, required=True)
    parser.add_argument("--results", type=Path)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--apply", action="store_true", help="apply the migration (default: dry run)")


def run_separation(args: argparse.Namespace) -> int:
    outcome = separate_runtime_storage(
        args.knowledge, args.agent, args.destination, results=args.results, apply=args.apply,
    )
    print(json.dumps(outcome, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    add_separation_arguments(parser)
    raise SystemExit(run_separation(parser.parse_args()))
