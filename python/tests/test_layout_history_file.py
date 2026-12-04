"""The repo's layout history file is valid (its IDs are checked by a real build)."""

from traffic_sim.layout_history import load_layout_history
from traffic_sim.pipeline import REFERENCE_DIR


def test_layout_history_file_is_valid() -> None:
    events = load_layout_history(REFERENCE_DIR / "layout_history.yaml")
    assert any(e.id.startswith("eglinton-crosstown") for e in events)
