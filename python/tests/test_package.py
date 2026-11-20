"""Package-level sanity tests."""

import traffic_sim


def test_version() -> None:
    """The package exposes its version."""
    assert traffic_sim.__version__ == "0.1.0"
