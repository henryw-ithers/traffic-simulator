"""Downloads the server cuts short (#56), against a local server."""

from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread

import pytest

from traffic_sim.fetch import http_download, http_get
from traffic_sim.raw import BuildError

BODY = bytes(range(256)) * 40


class CutShort(BaseHTTPRequestHandler):
    """Announces the whole rest of ``BODY`` but sends at most 4,000 bytes."""

    ranges = True

    def do_GET(self) -> None:
        asked = self.headers.get("Range")
        start = int(asked[6:-1]) if asked and self.ranges else 0
        self.send_response(206 if start else 200)
        self.send_header("Content-Length", str(len(BODY) - start))
        self.end_headers()
        self.wfile.write(BODY[start : start + 4000])

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def url() -> Iterator[str]:
    server = HTTPServer(("127.0.0.1", 0), CutShort)
    Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/file.csv"
    server.shutdown()


def test_get_resumes_until_the_file_is_whole(url: str) -> None:
    assert http_get(url) == BODY


def test_get_gives_up_if_the_server_never_sends_the_rest(
    url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(CutShort, "ranges", False)
    with pytest.raises(BuildError, match="cut short"):
        http_get(url)


def test_download_refuses_a_short_file(url: str, tmp_path: Path) -> None:
    with pytest.raises(BuildError, match="4,000 of 10240 bytes"):
        http_download(url, tmp_path / "file.csv")
