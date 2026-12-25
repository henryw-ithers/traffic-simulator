"""Command line: ``traffic-sim fetch``, ``build``, ``coverage``, ``examples``,
``split``, ``train``, ``search``, ``evaluate``, ``predict`` and ``collect-ttc``."""

from __future__ import annotations

import argparse
import sys
from datetime import time
from pathlib import Path

from traffic_sim.coverage import coverage
from traffic_sim.evaluate import evaluate
from traffic_sim.examples import examples
from traffic_sim.fetch import fetch
from traffic_sim.model_config import load_model_config
from traffic_sim.pipeline import REFERENCE_DIR, STUDY_AREA_FILE, build
from traffic_sim.raw import BuildError
from traffic_sim.saved_model import predict
from traffic_sim.search import load_search_settings, search
from traffic_sim.split import add_confirmation_set, split
from traffic_sim.train import train
from traffic_sim.ttc_realtime import START, UNTIL, collect

# /data at the repo root (gitignored). The package lives at python/src/traffic_sim.
# shortcut: resolves only from a repo checkout (editable install); pass
# --raw-dir/--data-dir/--out-dir explicitly if this is ever packaged.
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

    coverage_parser = commands.add_parser(
        "coverage",
        help="write the Study Area coverage summary, data-quality findings and map",
    )
    coverage_parser.add_argument(
        "--data-dir", type=Path, default=DATA_DIR, help="holds raw/, staged/, marts/"
    )
    coverage_parser.add_argument("--out-dir", type=Path, default=DATA_DIR / "coverage")
    coverage_parser.add_argument("--study-area", type=Path, default=STUDY_AREA_FILE)

    examples_parser = commands.add_parser(
        "examples",
        help="write the Volume Model's examples, one row per usable hourly movement",
    )
    examples_parser.add_argument(
        "--data-dir", type=Path, default=DATA_DIR, help="holds staged/ and marts/"
    )
    examples_parser.add_argument("--out-dir", type=Path, default=DATA_DIR / "marts")
    examples_parser.add_argument(
        "--split",
        type=Path,
        default=REFERENCE_DIR / "split.yaml",
        help="its location test intersections are never neighbours; "
        "if the file is missing, the neighbour columns are null",
    )

    split_parser = commands.add_parser(
        "split", help="draw the frozen location and time test sets (written once)"
    )
    split_parser.add_argument(
        "--examples", type=Path, default=DATA_DIR / "marts" / "examples.parquet"
    )
    split_parser.add_argument("--out", type=Path, default=REFERENCE_DIR / "split.yaml")
    seeds = split_parser.add_mutually_exclusive_group(required=True)
    seeds.add_argument("--seed", type=int, help="draw the split file")
    seeds.add_argument(
        "--confirmation-seed",
        type=int,
        help="add the Confirmation Set to the existing split file at --out",
    )
    split_parser.add_argument(
        "--force", action="store_true", help="overwrite an existing split file"
    )
    split_parser.add_argument(
        "--replace-confirmation-set",
        action="store_true",
        help="with --confirmation-seed: return the existing Confirmation Set's "
        "intersections to training and draw a new one",
    )

    train_parser = commands.add_parser(
        "train",
        help="train the Volume Model a Model Config names, evaluate it, log to MLflow",
    )
    train_parser.add_argument("config", type=Path, help="a Model Config (YAML)")
    train_parser.add_argument(
        "--examples", type=Path, default=DATA_DIR / "marts" / "examples.parquet"
    )
    train_parser.add_argument(
        "--out-dir", type=Path, help="default: data/models/<the config's name>"
    )
    train_parser.add_argument("--mlflow-dir", type=Path, default=DATA_DIR / "mlflow")
    train_parser.add_argument(
        "--q50-only",
        action="store_true",
        help="feature selection: fit q50 alone and score validation only",
    )
    train_parser.add_argument(
        "--confirm",
        action="store_true",
        help="also score the Confirmation Set, once: with --q50-only the q50 "
        "model (issue #36); without it, selection's three models and their "
        "calibrated band, with no refit and no test set (issue #50)",
    )

    search_parser = commands.add_parser(
        "search",
        help="search one quantile model's LightGBM settings with Optuna and write "
        "the winner as a Model Config; rerun to resume",
    )
    search_parser.add_argument("settings", type=Path, help="a search settings file")
    search_parser.add_argument(
        "--examples", type=Path, default=DATA_DIR / "marts" / "examples.parquet"
    )
    search_parser.add_argument(
        "--out-dir",
        type=Path,
        help="the study, curves and winner; default: data/searches/<its name>",
    )
    search_parser.add_argument("--mlflow-dir", type=Path, default=DATA_DIR / "mlflow")

    evaluate_parser = commands.add_parser(
        "evaluate",
        help="score a predictions table: MAE, GEH share, band coverage by slice",
    )
    evaluate_parser.add_argument("predictions", type=Path)
    evaluate_parser.add_argument(
        "--out", type=Path, help="default: metrics.parquet next to the predictions"
    )
    evaluate_parser.add_argument(
        "--filled",
        nargs="+",
        default=[],
        metavar="COLUMN",
        help="also slice by whether these examples columns are all filled",
    )

    predict_parser = commands.add_parser(
        "predict",
        help="predict a table of examples' rows with a full train run's saved model",
    )
    predict_parser.add_argument(
        "model_dir", type=Path, help="a full train run's model/ folder"
    )
    predict_parser.add_argument(
        "--examples",
        type=Path,
        required=True,
        help="rows to predict, with the examples' columns",
    )
    predict_parser.add_argument("--out", type=Path, required=True)

    collect_parser = commands.add_parser(
        "collect-ttc",
        help="record the 505 streetcar's live positions today (ADR-0019)",
    )
    collect_parser.add_argument("--raw-dir", type=Path, default=DATA_DIR / "raw")
    collect_parser.add_argument(
        "--start", type=time.fromisoformat, default=START, help="HH:MM, default 00:00"
    )
    collect_parser.add_argument(
        "--until",
        type=time.fromisoformat,
        default=UNTIL,
        help="HH:MM, default midnight at the end of the day",
    )

    args = parser.parse_args(argv)
    if args.command == "collect-ttc":
        polls = collect(args.raw_dir, args.start, args.until)
        print(f"{polls:,} polls; wrote {args.raw_dir / 'ttc-gtfs-realtime'}")
        return 0
    if args.command == "fetch":
        fetch(args.raw_dir, force=args.force)
        return 0
    try:
        if args.command == "coverage":
            coverage(args.data_dir, args.out_dir, study_area=args.study_area)
            print(f"wrote {args.out_dir}")
            return 0
        if args.command == "examples":
            split_file = args.split if args.split.is_file() else None
            if split_file is None:
                print(f"no split file at {args.split}: neighbour columns are null")
            for name, rows in examples(args.data_dir, args.out_dir, split_file).items():
                print(f"{name}: {rows:,}")
            print(f"wrote {args.out_dir}")
            return 0
        if args.command == "split" and args.confirmation_seed is not None:
            drawn = add_confirmation_set(
                args.examples,
                args.out,
                seed=args.confirmation_seed,
                replace=args.replace_confirmation_set,
            )
            print(f"Confirmation Set intersections: {len(drawn.confirmation.ids):,}")
            print(f"wrote {args.out}")
            return 0
        if args.command == "split":
            new_split = split(args.examples, args.out, seed=args.seed, force=args.force)
            print(f"location test intersections: {len(new_split.location_test_ids):,}")
            print(f"validation intersections: {len(new_split.validation_ids):,}")
            print(f"wrote {args.out}")
            return 0
        if args.command == "train":
            out_dir = args.out_dir or (
                DATA_DIR / "models" / load_model_config(args.config).name
            )
            run_id = train(
                args.config,
                args.examples,
                out_dir,
                args.mlflow_dir,
                args.q50_only,
                args.confirm,
            )
            print(f"wrote {out_dir}; MLflow run {run_id}")
            return 0
        if args.command == "search":
            out_dir = args.out_dir or (
                DATA_DIR / "searches" / load_search_settings(args.settings).name
            )
            winner = search(args.settings, args.examples, out_dir, args.mlflow_dir)
            print(f"wrote {winner}")
            return 0
        if args.command == "predict":
            rows = predict(args.model_dir, args.examples, args.out)
            print(f"predicted {rows:,} rows; wrote {args.out}")
            return 0
        if args.command == "evaluate":
            out = args.out or args.predictions.with_name("metrics.parquet")
            evaluate(args.predictions, out, args.filled)
            print(f"wrote {out}")
            return 0
        build(args.raw_dir, args.out_dir, study_area=args.study_area)
    except BuildError as error:
        print(f"{args.command} failed: {error}", file=sys.stderr)
        return 1
    print(f"wrote {args.out_dir / 'staged'} and {args.out_dir / 'marts'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
