"""Command line: ``traffic-sim fetch`` and ``traffic-sim build``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from traffic_sim.fetch import fetch
from traffic_sim.pipeline import STUDY_AREA_FILE, BuildError, build

# /data at the repo root (gitignored). The package lives at python/src/traffic_sim.
DATA_DIR = Path(__file__).resolve().parents[3] / "data"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="traffic-sim", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    fetch_parser = commands.add_parser(
        "fetch", help="download raw files from Toronto Open Data"
    )
    fetch_parser.add_argument("--raw-dir", type=Path, default=DATA_DIR / "raw")
    fetch_parser.add_argument(
        "--force", action="store_true", help="download again even if already present"
    )

    build_parser = commands.add_parser(
        "build", help="build staged and mart tables from the raw files"
    )
    build_parser.add_argument("--raw-dir", type=Path, default=DATA_DIR / "raw")
    build_parser.add_argument(
        "--out-dir", type=Path, default=DATA_DIR, help="gets staged/ and marts/"
    )
    build_parser.add_argument("--study-area", type=Path, default=STUDY_AREA_FILE)

    args = parser.parse_args(argv)
    if args.command == "fetch":
        fetch(args.raw_dir, force=args.force)
        return 0
    try:
        build(args.raw_dir, args.out_dir, study_area=args.study_area)
    except BuildError as error:
        print(f"build failed: {error}", file=sys.stderr)
        return 1
    print(f"wrote {args.out_dir / 'staged'} and {args.out_dir / 'marts'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
