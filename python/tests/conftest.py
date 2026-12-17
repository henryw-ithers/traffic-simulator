"""Build tests run against an empty layout history unless they pass their own.

The real ``reference/layout_history.yaml`` names real Centreline IDs that the
hand-made fixtures don't contain; ``test_layout_history_file`` checks it.
"""

from collections.abc import Iterator

import pytest

import traffic_sim.examples
import traffic_sim.fetch
import traffic_sim.pipeline


@pytest.fixture(scope="session", autouse=True)
def empty_layout_history(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    path = tmp_path_factory.getbasetemp() / "empty_layout_history.yaml"
    path.write_text("[]\n")
    # Likewise the real station dates name stations the fixture GTFS lacks.
    station_dates = tmp_path_factory.getbasetemp() / "empty_station_dates.csv"
    station_dates.write_text("line,station,opened,closed,longitude,latitude,source\n")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(traffic_sim.pipeline, "LAYOUT_HISTORY_FILE", path)
        patch.setattr(traffic_sim.pipeline, "STATION_DATES_FILE", station_dates)
        # The real continuations name real intersections the fixtures lack.
        patch.setattr(traffic_sim.examples, "CONTINUATIONS_FILE", path)
        # Fetch pauses between climate requests; fakes need no politeness.
        patch.setattr(traffic_sim.fetch, "PAUSE_SECONDS", 0)
        yield
