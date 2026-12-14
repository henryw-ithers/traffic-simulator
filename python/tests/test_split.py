"""Split seam tests (issue #16): write a fixture examples table, run ``split``,
read the split file back and label the examples with it.

Fixture: Study Area intersections 1 to 8 and citywide intersections 101 to 110,
each counted on 2019-05-07, 2024-05-07 and 2025-05-06 (one example per count).
"""

from datetime import date
from pathlib import Path

import duckdb
import pytest

from traffic_sim.cli import main
from traffic_sim.raw import BuildError
from traffic_sim.split import (
    CUT_OFF,
    Split,
    add_confirmation_set,
    label_examples,
    load_split,
    split,
)

STUDY_AREA = range(1, 9)
CITYWIDE = range(101, 111)
DATES = ["2019-05-07", "2024-05-07", "2025-05-06"]


@pytest.fixture()
def examples_path(tmp_path: Path) -> Path:
    rows = [
        (n, day, cid, cid in STUDY_AREA)
        for n, (cid, day) in enumerate(
            (cid, day) for cid in [*STUDY_AREA, *CITYWIDE] for day in DATES
        )
    ]
    path = tmp_path / "examples.parquet"
    con = duckdb.connect()
    con.execute("""CREATE TABLE e (count_id BIGINT, count_date DATE,
        centreline_intersection_id BIGINT, in_study_area BOOLEAN)""")
    con.executemany("INSERT INTO e VALUES (?, ?, ?, ?)", rows)
    con.execute(f"""COPY (SELECT *, [{{'dataset': 'tmc', 'download_date':
        DATE '2026-12-04'}}] AS provenance FROM e) TO '{path}' (FORMAT parquet)""")
    return path


def labels(examples_path: Path, drawn: Split) -> dict[tuple[int, str], tuple]:
    rows = label_examples(duckdb.connect(), examples_path, drawn).fetchall()
    # columns: ..., split_set, never_counted (the last two)
    return {(r[2], str(r[1])): (r[-2], r[-1]) for r in rows}


def test_same_seed_gives_the_same_split(examples_path: Path, tmp_path: Path) -> None:
    a = split(examples_path, tmp_path / "a.yaml", seed=7)
    b = split(examples_path, tmp_path / "b.yaml", seed=7)
    assert (a.location_test_ids, a.validation_ids) == (
        b.location_test_ids,
        b.validation_ids,
    )
    assert (tmp_path / "a.yaml").read_text() == (tmp_path / "b.yaml").read_text()
    c = split(examples_path, tmp_path / "c.yaml", seed=8)
    assert c.location_test_ids != a.location_test_ids


def test_location_test_is_a_quarter_of_study_area_intersections(
    examples_path: Path, tmp_path: Path
) -> None:
    drawn = split(examples_path, tmp_path / "s.yaml", seed=7)
    assert len(drawn.location_test_ids) == 2  # 25% of 8
    assert set(drawn.location_test_ids) <= set(STUDY_AREA)
    assert not set(drawn.validation_ids) & set(drawn.location_test_ids)


def test_split_file_round_trips_with_its_record(
    examples_path: Path, tmp_path: Path
) -> None:
    drawn = split(examples_path, tmp_path / "s.yaml", seed=7)
    loaded = load_split(tmp_path / "s.yaml")
    assert loaded == drawn
    assert (loaded.seed, loaded.location_share, loaded.cut_off) == (
        7,
        0.25,
        date(2025, 1, 1),
    )
    assert loaded.drawn == date.today()
    assert [(s.dataset, s.download_date) for s in loaded.provenance] == [
        ("tmc", date(2026, 12, 4))
    ]


def test_no_intersection_in_both_training_and_location_test(
    examples_path: Path, tmp_path: Path
) -> None:
    drawn = split(examples_path, tmp_path / "s.yaml", seed=7)
    by_set: dict[str, set[int]] = {}
    for (cid, _), (split_set, _) in labels(examples_path, drawn).items():
        by_set.setdefault(split_set, set()).add(cid)
    assert by_set["location_test"] == set(drawn.location_test_ids)
    assert not by_set["training"] & by_set["location_test"]
    assert not by_set["validation"] & by_set["location_test"]
    assert not by_set["time_test"] & by_set["location_test"]


def test_nothing_before_the_cut_off_in_time_test(
    examples_path: Path, tmp_path: Path
) -> None:
    drawn = split(examples_path, tmp_path / "s.yaml", seed=7)
    labelled = labels(examples_path, drawn)
    time_test = [day for (_, day), (s, _) in labelled.items() if s == "time_test"]
    assert time_test and all(date.fromisoformat(d) >= CUT_OFF for d in time_test)
    before = [s for (_, d), (s, _) in labelled.items() if d < "2025-01-01"]
    assert "time_test" not in before


def test_set_labels_on_a_hand_made_split(examples_path: Path) -> None:
    drawn = Split(
        seed=1,
        location_share=0.25,
        cut_off=date(2025, 1, 1),
        validation_share=0.1,
        validation_cut_off=date(2024, 1, 1),
        drawn=date(2026, 12, 4),
        location_test_ids=[1, 2],
        validation_ids=[3, 101],
        provenance=[],
    )
    got = labels(examples_path, drawn)
    expected = {
        # location test: every year, never_counted
        (1, "2019-05-07"): ("location_test", True),
        (2, "2025-05-06"): ("location_test", True),
        # validation by location, any year before the cut-off
        (3, "2019-05-07"): ("validation", False),
        (101, "2024-05-07"): ("validation", False),
        # after the cut-off: time test in the Study Area, unused outside it
        (3, "2025-05-06"): ("time_test", False),
        (4, "2025-05-06"): ("time_test", False),
        (102, "2025-05-06"): ("unused", False),
        # validation by time: the last training year
        (4, "2024-05-07"): ("validation", False),
        (102, "2024-05-07"): ("validation", False),
        # training: the rest
        (4, "2019-05-07"): ("training", False),
        (102, "2019-05-07"): ("training", False),
    }
    assert {key: got[key] for key in expected} == expected


def test_refuses_to_overwrite_without_force(
    examples_path: Path, tmp_path: Path
) -> None:
    out = tmp_path / "s.yaml"
    out.write_text("frozen\n")
    with pytest.raises(BuildError, match="--force"):
        split(examples_path, out, seed=7)
    assert out.read_text() == "frozen\n"
    assert main(["split", "--examples", str(examples_path), "--out", str(out),
                 "--seed", "7"]) == 1  # fmt: skip
    assert out.read_text() == "frozen\n"
    assert main(["split", "--examples", str(examples_path), "--out", str(out),
                 "--seed", "7", "--force"]) == 0  # fmt: skip
    assert load_split(out).seed == 7


# --- Confirmation Set (issue #27) ------------------------------------------


def test_confirmation_set_is_added_leaving_the_split_byte_for_byte(
    examples_path: Path, tmp_path: Path
) -> None:
    out = tmp_path / "s.yaml"
    drawn = split(examples_path, out, seed=7)
    before = out.read_bytes()
    assert main(["split", "--examples", str(examples_path), "--out", str(out),
                 "--confirmation-seed", "11"]) == 0  # fmt: skip
    assert out.read_bytes().startswith(before)
    loaded = load_split(out)
    assert loaded.model_dump(exclude={"confirmation"}) == drawn.model_dump(
        exclude={"confirmation"}
    )
    confirmation = loaded.confirmation
    assert confirmation is not None
    assert (confirmation.seed, confirmation.share) == (11, 0.1)
    assert confirmation.drawn == date.today()
    # 18 intersections counted before the cut-off, less 2 location test and
    # 2 validation: 10% of 14 rounds to 1, never a held-out intersection.
    assert len(confirmation.ids) == 1
    assert not set(confirmation.ids) & set(
        drawn.location_test_ids + drawn.validation_ids
    )


def test_confirmation_set_is_seeded_and_frozen(
    examples_path: Path, tmp_path: Path
) -> None:
    for name in ("a", "b"):
        split(examples_path, tmp_path / f"{name}.yaml", seed=7)
        add_confirmation_set(examples_path, tmp_path / f"{name}.yaml", seed=11)
    assert (tmp_path / "a.yaml").read_text() == (tmp_path / "b.yaml").read_text()
    frozen = (tmp_path / "a.yaml").read_bytes()
    with pytest.raises(BuildError, match="Confirmation Set"):
        add_confirmation_set(examples_path, tmp_path / "a.yaml", seed=12)
    assert (tmp_path / "a.yaml").read_bytes() == frozen


def test_confirmation_labels_take_every_pre_cut_off_row_there(
    examples_path: Path,
) -> None:
    drawn = Split(
        seed=1,
        location_share=0.25,
        cut_off=date(2025, 1, 1),
        validation_share=0.1,
        validation_cut_off=date(2024, 1, 1),
        drawn=date(2026, 12, 4),
        location_test_ids=[1, 2],
        validation_ids=[3, 101],
        provenance=[],
        confirmation={"seed": 5, "share": 0.1, "drawn": date(2026, 12, 8),
                      "ids": [4, 102]},
    )  # fmt: skip
    got = labels(examples_path, drawn)
    expected = {
        (4, "2019-05-07"): ("confirmation", False),
        (4, "2024-05-07"): ("confirmation", False),  # not validation by date
        (4, "2025-05-06"): ("time_test", False),  # the test sets are unchanged
        (102, "2024-05-07"): ("confirmation", False),
        (102, "2025-05-06"): ("unused", False),
        (3, "2019-05-07"): ("validation", False),
        (5, "2024-05-07"): ("validation", False),
        (5, "2019-05-07"): ("training", False),
    }
    assert {key: got[key] for key in expected} == expected


# --- Replacing the Confirmation Set (issue #41) ----------------------------


def test_replacing_a_confirmation_set_needs_the_explicit_option(
    examples_path: Path, tmp_path: Path
) -> None:
    out = tmp_path / "s.yaml"
    split(examples_path, out, seed=7)
    add_confirmation_set(examples_path, out, seed=11)
    frozen = out.read_bytes()
    assert main(["split", "--examples", str(examples_path), "--out", str(out),
                 "--confirmation-seed", "12"]) == 1  # fmt: skip
    assert out.read_bytes() == frozen
    assert main(["split", "--examples", str(examples_path), "--out", str(out),
                 "--confirmation-seed", "12", "--force"]) == 1  # fmt: skip
    assert out.read_bytes() == frozen
    assert main(["split", "--examples", str(examples_path), "--out", str(out),
                 "--confirmation-seed", "12",
                 "--replace-confirmation-set"]) == 0  # fmt: skip
    assert load_split(out).confirmation.seed == 12


def test_replacing_returns_the_old_set_to_training_and_keeps_the_rest(
    examples_path: Path, tmp_path: Path
) -> None:
    out = tmp_path / "s.yaml"
    drawn = split(examples_path, out, seed=7)
    head = out.read_bytes()
    old = add_confirmation_set(examples_path, out, seed=11)
    before = labels(examples_path, old)
    new = add_confirmation_set(examples_path, out, seed=13, replace=True)

    # The file: the split's lines byte for byte, then one Confirmation Set
    # recording both seeds and the draw date.
    assert out.read_bytes().startswith(head)
    assert out.read_text().count("confirmation:") == 1
    assert load_split(out) == new
    assert new.model_dump(exclude={"confirmation"}) == drawn.model_dump(
        exclude={"confirmation"}
    )
    assert (new.confirmation.seed, new.confirmation.previous_seed) == (13, 11)
    assert (new.confirmation.share, new.confirmation.drawn) == (0.1, date.today())

    # The new draw is a fresh 10% of the same pool: the old set is back in it.
    fresh = tmp_path / "fresh.yaml"
    split(examples_path, fresh, seed=7)
    assert (
        new.confirmation.ids
        == add_confirmation_set(examples_path, fresh, seed=13).confirmation.ids
    )
    [old_id], [new_id] = old.confirmation.ids, new.confirmation.ids
    assert old_id != new_id

    after = labels(examples_path, new)
    assert after[(old_id, "2019-05-07")] == ("training", False)
    assert after[(old_id, "2024-05-07")] == ("validation", False)
    assert after[(new_id, "2019-05-07")] == ("confirmation", False)
    assert after[(new_id, "2024-05-07")] == ("confirmation", False)
    # Every other row keeps its label: validation intersections, the location
    # test set and the time test set are unchanged.
    for key, label in before.items():
        if key[0] not in (old_id, new_id) or key[1] == "2025-05-06":
            assert after[key] == label, key
