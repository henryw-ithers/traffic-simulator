"""SUMO determinism check (ADR-0009, validation.md verification gates).

Same SUMO version, network, demand and seed must give identical output; a
different seed must give different output. Runs are separate processes so
nothing leaks between them.
"""

import re
import subprocess
from pathlib import Path

import pytest

sumolib = pytest.importorskip("sumolib", reason="install the 'sim' extra")

# Probabilistic flows draw from SUMO's RNG, so the seed changes departures.
ROUTES = """<routes>
    <flow id="we" begin="0" end="600" probability="0.3" from="A1B1" to="B1C1"/>
    <flow id="ns" begin="0" end="600" probability="0.3" from="B2B1" to="B1B0"/>
    <flow id="ew" begin="0" end="600" probability="0.2" from="C1B1" to="B1A1"/>
</routes>
"""


@pytest.fixture(scope="module")
def scenario(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    """A 3x3 signalized grid with three crossing flows."""
    root = tmp_path_factory.mktemp("sumo")
    net = root / "grid.net.xml"
    subprocess.run(
        [
            sumolib.checkBinary("netgenerate"),
            "--grid",
            "--grid.number=3",
            "--tls.guess=true",
            "--output-file",
            str(net),
        ],
        check=True,
        capture_output=True,
    )
    routes = root / "flows.rou.xml"
    routes.write_text(ROUTES)
    return net, routes


def run_sumo(net: Path, routes: Path, seed: int, out: Path) -> str:
    """Run SUMO headless and return its trip output with XML comments removed."""
    subprocess.run(
        [
            sumolib.checkBinary("sumo"),
            "--net-file",
            str(net),
            "--route-files",
            str(routes),
            "--seed",
            str(seed),
            "--end",
            "900",
            "--tripinfo-output",
            str(out),
            "--no-step-log",
        ],
        check=True,
        capture_output=True,
    )
    # SUMO writes a comment header with the generation time and options.
    return re.sub(r"<!--.*?-->", "", out.read_text(), flags=re.DOTALL)


def test_same_seed_gives_identical_output(scenario, tmp_path) -> None:
    net, routes = scenario
    first = run_sumo(net, routes, seed=42, out=tmp_path / "a.xml")
    second = run_sumo(net, routes, seed=42, out=tmp_path / "b.xml")
    assert "<tripinfo " in first, "no vehicles completed; the check would be vacuous"
    assert first == second


def test_different_seed_gives_different_output(scenario, tmp_path) -> None:
    net, routes = scenario
    first = run_sumo(net, routes, seed=42, out=tmp_path / "a.xml")
    other = run_sumo(net, routes, seed=43, out=tmp_path / "c.xml")
    assert first != other
