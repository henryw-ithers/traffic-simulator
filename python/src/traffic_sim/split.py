"""The Volume Model's frozen split: ``traffic-sim split`` (issue #16).

``split`` reads the examples table and writes the split file once, a YAML record
of the seed, shares, cut-offs, the intersections drawn and the examples'
provenance. ``label_examples`` reads it back onto the examples: every example
gets one ``split_set``, checked in this order:

1. ``location_test``: the example's intersection is one of the location test
   intersections, a seeded random ``location_share`` of the Study Area
   intersections with at least one example. Every count there, in every year.
2. ``time_test``: on or after ``cut_off``, in the Study Area.
3. ``unused``: on or after ``cut_off``, outside the Study Area. Evaluation is
   Study Area only, and training stays strictly before the cut-off.
4. ``validation`` at a validation intersection (a seeded random
   ``validation_share`` of the remaining intersections, citywide, with an
   example before the cut-off): every example before ``cut_off``.
5. ``confirmation``: before ``cut_off`` at a Confirmation Set intersection
   (issue #27), if the split file has one.
6. ``validation`` on or after ``validation_cut_off`` (the last year before the
   cut-off). Validation's two halves rehearse the two test sets' jobs, a
   never-seen intersection and the next year, inside training data, so tuning
   never touches the test sets.
7. ``training``: everything else.

The Confirmation Set is added later, to an existing split file, by
``add_confirmation_set``: a seeded random ``CONFIRMATION_SHARE`` of the
intersections, citywide, with an example before the cut-off that are in
neither the location test nor validation. Every example there before the
cut-off is kept out of every fit and comparison, so the chosen feature set can
be confirmed once on intersections no decision touched. Its 2024 examples
leave validation's next-year half; the location and time test sets are
unchanged.

A Confirmation Set is replaced only when asked (``replace``, issue #41): the
old one's intersections return to training (their last-year examples to
validation's next-year half), a new seeded ``CONFIRMATION_SHARE`` is drawn
from the same pool, and the file records the old seed as ``previous_seed``.
Validation's intersections and both test sets are unchanged.

``never_counted`` is true for location test rows: the model never saw a count
at that intersection.
"""

from __future__ import annotations

import random
from datetime import date
from pathlib import Path

import duckdb
import yaml
from pydantic import BaseModel, ConfigDict, ValidationError

from traffic_sim.raw import BuildError
from traffic_sim.staging import sql_string

LOCATION_SHARE = 0.25  # D1 on #13
CUT_OFF = date(2025, 1, 1)  # D2 on #13
VALIDATION_SHARE = 0.10
VALIDATION_CUT_OFF = date(2024, 1, 1)
CONFIRMATION_SHARE = 0.10  # #25, user story 6

# The split_set values label_examples gives
TRAINING = "training"
VALIDATION = "validation"
LOCATION_TEST = "location_test"
TIME_TEST = "time_test"
UNUSED = "unused"
CONFIRMATION = "confirmation"  # issue #27


class DatasetDownload(BaseModel):
    """One source dataset of the examples and the day it was downloaded."""

    model_config = ConfigDict(extra="forbid")

    dataset: str
    download_date: date


class Confirmation(BaseModel):
    """The Confirmation Set, drawn after the rest of the split (issue #27)."""

    model_config = ConfigDict(extra="forbid")

    seed: int
    share: float
    drawn: date
    ids: list[int]
    # The seed of the Confirmation Set this one replaced (issue #41), if any
    previous_seed: int | None = None


class Split(BaseModel):
    """The split file's contents."""

    model_config = ConfigDict(extra="forbid")

    seed: int
    location_share: float
    cut_off: date
    validation_share: float
    validation_cut_off: date
    drawn: date
    provenance: list[DatasetDownload]
    location_test_ids: list[int]
    validation_ids: list[int]
    confirmation: Confirmation | None = None


def split(examples: Path, out: Path, *, seed: int, force: bool = False) -> Split:
    """Draw the split from the ``examples`` table and write it to ``out``.

    Raises BuildError if ``examples`` is missing, or if ``out`` exists and
    ``force`` is false.
    """
    require_examples(examples)
    if Path(out).exists() and not force:
        raise BuildError(f"{out} exists; the split is frozen (--force to redraw)")
    source = f"read_parquet({sql_string(examples)})"
    con = duckdb.connect()

    def ids(where: str) -> list[int]:
        rows = con.execute(f"""SELECT DISTINCT centreline_intersection_id
            FROM {source} WHERE {where} ORDER BY 1""").fetchall()
        return [row[0] for row in rows]

    # Stdlib, not NumPy: numpy isn't a direct dependency. One seeded stream
    # draws the location test set, then validation.
    rng = random.Random(seed)

    def draw(pool: list[int], share: float) -> list[int]:
        return sorted(rng.sample(pool, round(share * len(pool))))

    location_test = draw(ids("in_study_area"), LOCATION_SHARE)
    validation = draw(
        ids(f"""count_date < DATE '{CUT_OFF}'
            AND centreline_intersection_id NOT IN ({id_list(location_test)})"""),
        VALIDATION_SHARE,
    )
    split = Split(
        seed=seed,
        location_share=LOCATION_SHARE,
        cut_off=CUT_OFF,
        validation_share=VALIDATION_SHARE,
        validation_cut_off=VALIDATION_CUT_OFF,
        drawn=date.today(),
        provenance=examples_provenance(examples),
        location_test_ids=location_test,
        validation_ids=validation,
    )
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(
        "# The frozen Volume Model split (issue #16): written once by\n"
        "# `traffic-sim split`; see traffic_sim/split.py for the set rules.\n"
        # exclude_none: no ``confirmation: null`` for add_confirmation_set to
        # duplicate when it appends the key
        + yaml.safe_dump(split.model_dump(exclude_none=True), sort_keys=False),
        encoding="utf-8",
    )
    return split


def require_examples(examples: Path) -> None:
    """Raise BuildError if there's no examples table at ``examples``."""
    if not Path(examples).is_file():
        raise BuildError(f"no examples table at {examples}; run traffic-sim examples")


def examples_provenance_sql(examples: Path) -> str:
    """A SQL scalar subquery: every source dataset and download date in the
    examples table's ``provenance`` column, sorted."""
    return f"""(SELECT list_sort(list_distinct(flatten(list(DISTINCT provenance))))
        FROM read_parquet({sql_string(examples)}))"""


def examples_provenance(examples: Path) -> list[DatasetDownload]:
    """The examples table's source datasets and download dates, sorted."""
    [(sources,)] = duckdb.sql(f"SELECT {examples_provenance_sql(examples)}").fetchall()
    return [DatasetDownload.model_validate(s) for s in sources or []]


def provenance_text(sources: list[DatasetDownload]) -> str:
    """``dataset download_date; ...``, sorted, as examples_dropped.csv writes it."""
    return "; ".join(
        f"{s.dataset} {s.download_date}"
        for s in sorted(sources, key=lambda s: (s.dataset, s.download_date))
    )


def id_list(ids: list[int]) -> str:
    """``ids`` for a SQL ``IN (...)``; ``NULL`` (matching nothing) if empty."""
    return ", ".join(map(str, ids)) or "NULL"


def add_confirmation_set(
    examples: Path, path: Path, *, seed: int, replace: bool = False
) -> Split:
    """Draw the Confirmation Set with ``seed`` and append it to the split file
    at ``path``, leaving the file's existing bytes as they are.

    With ``replace`` (issue #41), an existing Confirmation Set is replaced: its
    block is cut from the end of the file, its intersections return to the
    pool (so to training), and the new block records its seed as
    ``previous_seed``. Everything before the old block is left byte for byte.

    Raises BuildError if ``examples`` or the split file is missing, or if the
    split file already has a Confirmation Set and ``replace`` is false.
    """
    existing = load_split(path)
    if existing.confirmation is not None and not replace:
        raise BuildError(
            f"{path} already has a Confirmation Set; it is frozen "
            "(--replace-confirmation-set to replace it)"
        )
    require_examples(examples)
    kept = Path(path).read_text("utf-8")
    previous_seed = None
    if existing.confirmation is not None:
        kept = without_confirmation_block(kept, path)
        previous_seed = existing.confirmation.seed
    held_out = id_list(existing.location_test_ids + existing.validation_ids)
    pool = [row[0] for row in duckdb.sql(f"""SELECT DISTINCT centreline_intersection_id
            FROM read_parquet({sql_string(examples)})
            WHERE count_date < DATE '{existing.cut_off}'
                AND centreline_intersection_id NOT IN ({held_out})
            ORDER BY 1""").fetchall()]
    confirmation = Confirmation(
        seed=seed,
        share=CONFIRMATION_SHARE,
        drawn=date.today(),
        ids=sorted(
            random.Random(seed).sample(pool, round(CONFIRMATION_SHARE * len(pool)))
        ),
        previous_seed=previous_seed,
    )
    if previous_seed is None:
        comment = (
            "# The Confirmation Set (issue #27): appended by `traffic-sim split\n"
            "# --confirmation-seed`, before any part 2 comparison; the lines\n"
            "# above are unchanged.\n"
        )
    else:
        comment = (
            "# The Confirmation Set, replaced (issue #41) by `traffic-sim split\n"
            "# --confirmation-seed --replace-confirmation-set`: the Confirmation\n"
            f"# Set drawn with seed {previous_seed} returned to training and this\n"
            "# one was drawn; the lines above are unchanged.\n"
        )
    Path(path).write_text(
        kept
        + comment
        + yaml.safe_dump(
            {"confirmation": confirmation.model_dump(exclude_none=True)},
            sort_keys=False,
        ),
        encoding="utf-8",
    )
    return existing.model_copy(update={"confirmation": confirmation})


def without_confirmation_block(text: str, path: Path) -> str:
    """``text`` (a split file) up to its Confirmation Set block: the top-level
    ``confirmation:`` key, which is always last, and the comment lines just
    above it."""
    lines = text.splitlines(keepends=True)
    starts = [i for i, line in enumerate(lines) if line.startswith("confirmation:")]
    if not starts or any(
        line[:1] not in (" ", "-", "\n", "\r") for line in lines[starts[-1] + 1 :]
    ):
        raise BuildError(f"{path}: the Confirmation Set block isn't the file's last")
    start = starts[-1]
    while start > 0 and lines[start - 1].startswith("#"):
        start -= 1
    return "".join(lines[:start])


def load_split(path: Path) -> Split:
    """Read and validate a split file; raise BuildError if missing or invalid."""
    if not Path(path).is_file():
        raise BuildError(f"no split file at {path}; run traffic-sim split")
    try:
        return Split.model_validate(yaml.safe_load(Path(path).read_text("utf-8")))
    except ValidationError as error:
        raise BuildError(f"{path}: invalid split file: {error}") from error


def label_examples(
    con: duckdb.DuckDBPyConnection, examples: Path, split: Split
) -> duckdb.DuckDBPyRelation:
    """The examples table with ``split_set`` and ``never_counted`` appended."""
    confirmation = split.confirmation.ids if split.confirmation else []
    return con.sql(f"""
        SELECT *, split_set = '{LOCATION_TEST}' AS never_counted FROM (
        SELECT *, CASE
                WHEN centreline_intersection_id IN ({id_list(split.location_test_ids)})
                    THEN '{LOCATION_TEST}'
                WHEN count_date >= DATE '{split.cut_off}' AND in_study_area
                    THEN '{TIME_TEST}'
                WHEN count_date >= DATE '{split.cut_off}' THEN '{UNUSED}'
                WHEN centreline_intersection_id IN ({id_list(split.validation_ids)})
                    THEN '{VALIDATION}'
                WHEN centreline_intersection_id IN ({id_list(confirmation)})
                    THEN '{CONFIRMATION}'
                WHEN count_date >= DATE '{split.validation_cut_off}'
                    THEN '{VALIDATION}'
                ELSE '{TRAINING}' END AS split_set
        FROM read_parquet({sql_string(examples)}))
        """)
