"""The image downloader must not reach the server's own network.

Image URLs come from the analysed page, so without these checks anyone could make the
server fetch localhost, the Docker services (db, redis) or the cloud metadata address.
No test here touches the network: a local HTTP server stands in for every "public" host,
and DNS answers for made-up names are faked.
"""

from __future__ import annotations

import http.server
import socket
import ssl
import threading
from collections.abc import Iterator

import pytest

from app.ai.vision import detector
from app.config import get_settings

PUBLIC = "8.8.8.8"
OTHER_PUBLIC = "8.8.4.4"


@pytest.fixture(autouse=True)
def strict_downloads(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    # Set it explicitly, so a developer's backend/.env cannot turn the check off here.
    monkeypatch.setenv("ALLOW_PRIVATE_IMAGE_URLS", "false")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


class FakeDNS:
    """Answers for made-up host names; other names go to the real resolver."""

    def __init__(self) -> None:
        self.answers: dict[str, list[list[str]]] = {}
        self.lookups: list[str] = []

    def __setitem__(self, host: str, addresses: list[str]) -> None:
        self.answers[host] = [addresses]

    def change_after_first_lookup(self, host: str, first: list[str], then: list[str]) -> None:
        self.answers[host] = [first, then]

    def resolve(self, host: str) -> list[str]:
        self.lookups.append(host)
        queue = self.answers[host]
        return queue.pop(0) if len(queue) > 1 else queue[0]


@pytest.fixture
def dns(monkeypatch: pytest.MonkeyPatch) -> FakeDNS:
    fake = FakeDNS()
    real_getaddrinfo = socket.getaddrinfo

    def getaddrinfo(host, port, *args, **kwargs):
        if host not in fake.answers:
            return real_getaddrinfo(host, port, *args, **kwargs)
        return [
            (socket.AF_INET6, socket.SOCK_STREAM, 6, "", (address, port, 0, 0))
            if ":" in address
            else (socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port))
            for address in fake.resolve(host)
        ]

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    return fake


class _Handler(http.server.BaseHTTPRequestHandler):
    redirects = {
        "/to-metadata-name": "http://metadata.internal/latest/meta-data/",
        "/to-metadata-ip": "http://169.254.169.254/latest/meta-data/",
        "/to-loopback": "http://127.0.0.1/admin",
        "/to-ftp": "ftp://files.example/image.jpg",
        "/to-file": "file:///etc/passwd",
        "/to-cdn": "http://cdn.example/image.jpg",
    }

    def do_GET(self) -> None:  # noqa: N802 (http.server's name)
        self.server.seen.append((self.path, self.headers.get("Host")))  # type: ignore[attr-defined]
        if self.path in self.redirects:
            self.send_response(302)
            self.send_header("Location", self.redirects[self.path])
            self.end_headers()
            return
        body = b"image-bytes"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def server() -> Iterator[http.server.ThreadingHTTPServer]:
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    httpd.seen = []  # type: ignore[attr-defined]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def connections(
    monkeypatch: pytest.MonkeyPatch, server: http.server.ThreadingHTTPServer
) -> list[tuple[str, int]]:
    """Every (address, port) the downloader connects to; all of them reach `server`."""
    made: list[tuple[str, int]] = []

    def open_socket(target, *args):
        made.append(target)
        return socket.create_connection(("127.0.0.1", server.server_address[1]), *args)

    monkeypatch.setattr(detector, "_open_socket", open_socket)
    return made


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.0.0.5",
        "172.16.3.4",
        "192.168.1.1",
        "169.254.169.254",  # cloud metadata
        "100.64.0.1",  # carrier-grade NAT
        "0.0.0.0",
        "224.0.0.1",
        "255.255.255.255",
        "::1",
        "::",
        "fe80::1",
        "fe80::1%eth0",
        "fc00::1",
        "::ffff:127.0.0.1",
        "::ffff:169.254.169.254",
        "2002:7f00:1::1",  # 6to4 wrapping 127.0.0.1
        "2002:a9fe:a9fe::1",  # 6to4 wrapping 169.254.169.254
    ],
)
def test_internal_addresses_are_not_public(address: str):
    assert not detector._is_public_address(address)


@pytest.mark.parametrize(
    "address", ["8.8.8.8", "93.184.216.34", "2606:4700:4700::1111", "::ffff:8.8.8.8"]
)
def test_public_addresses_are_public(address: str):
    assert detector._is_public_address(address)


def test_a_public_host_is_fetched_from_the_address_that_was_checked(dns, server, connections):
    dns["shop.example"] = [PUBLIC]

    assert detector._download_image("http://shop.example/image.jpg") == b"image-bytes"
    assert connections == [(PUBLIC, 80)]
    assert server.seen == [("/image.jpg", "shop.example")]  # the Host header keeps the name


def test_a_second_dns_answer_cannot_swap_in_an_internal_address(dns, server, connections):
    # DNS rebinding: public when checked, internal if the connection looked the name up again.
    dns.change_after_first_lookup("rebind.example", first=[PUBLIC], then=["127.0.0.1"])

    assert detector._download_image("http://rebind.example/image.jpg") == b"image-bytes"
    assert dns.lookups == ["rebind.example"]  # looked up once, by the check
    assert connections == [(PUBLIC, 80)]  # and the connection went to that answer


@pytest.mark.parametrize(
    ("url", "answers"),
    [
        ("http://localhost/image.jpg", None),
        ("http://127.0.0.1/image.jpg", None),
        ("http://[::1]/image.jpg", None),
        ("http://169.254.169.254/latest/meta-data/", None),
        ("http://redis/", ["172.18.0.3"]),  # a Docker service name
        ("http://mixed.example/image.jpg", [PUBLIC, "10.0.0.7"]),  # one bad answer is enough
        ("http://db:5432/", None),  # not port 80 or 443
        ("http://shop.example:8080/image.jpg", [PUBLIC]),
        ("https://shop.example:8443/image.jpg", [PUBLIC]),
        ("ftp://shop.example/image.jpg", [PUBLIC]),
        ("file:///etc/passwd", None),
    ],
)
def test_internal_or_unusual_urls_are_refused_before_connecting(
    dns, connections, url: str, answers: list[str] | None
):
    host = url.split("/")[2].split(":")[0]
    if answers:
        dns[host] = answers

    with pytest.raises(detector.DownloadError):
        detector._download_image(url)
    assert connections == []


@pytest.mark.parametrize(
    ("path", "reason"),
    [
        ("/to-metadata-name", "non-public address"),
        ("/to-metadata-ip", "non-public address"),
        ("/to-loopback", "non-public address"),
        ("/to-ftp", "unknown url type"),  # the opener has no ftp: handler at all
        ("/to-file", "HTTP 302"),  # urllib itself refuses to follow it
    ],
)
def test_redirects_to_internal_addresses_or_other_schemes_are_refused(
    dns, server, connections, path: str, reason: str
):
    dns["shop.example"] = [PUBLIC]
    dns["metadata.internal"] = ["169.254.169.254"]
    dns["files.example"] = [PUBLIC]

    with pytest.raises(detector.DownloadError, match=reason):
        detector._download_image(f"http://shop.example{path}")
    assert connections == [(PUBLIC, 80)]  # only the first, public hop
    assert [seen_path for seen_path, _ in server.seen] == [path]


def test_redirects_to_public_hosts_are_followed_and_checked(dns, server, connections):
    dns["shop.example"] = [PUBLIC]
    dns["cdn.example"] = [OTHER_PUBLIC]

    assert detector._download_image("http://shop.example/to-cdn") == b"image-bytes"
    assert connections == [(PUBLIC, 80), (OTHER_PUBLIC, 80)]
    assert server.seen == [("/to-cdn", "shop.example"), ("/image.jpg", "cdn.example")]


def test_https_connects_to_the_checked_address_but_verifies_the_host_name(
    monkeypatch: pytest.MonkeyPatch,
):
    made: list[tuple[str, int]] = []
    names: list[str] = []
    # A real TCP pair: on Linux socketpair() gives Unix sockets, which refuse TCP_NODELAY.
    with socket.create_server(("127.0.0.1", 0)) as listener:
        ours = socket.create_connection(listener.getsockname())
        theirs, _ = listener.accept()

    class RecordingContext:
        verify_mode = ssl.CERT_REQUIRED
        check_hostname = True
        post_handshake_auth = False

        def wrap_socket(self, sock, server_hostname=None, **kwargs):
            names.append(server_hostname)
            return sock

    def open_socket(target, *args):
        made.append(target)
        return ours

    monkeypatch.setattr(detector, "_open_socket", open_socket)
    connection = detector._PinnedHTTPSConnection(
        PUBLIC, "shop.example", 443, context=RecordingContext()
    )
    try:
        connection.connect()
    finally:
        connection.close()
        theirs.close()

    assert made == [(PUBLIC, 443)]
    assert names == ["shop.example"]


def test_local_testing_can_allow_private_addresses(
    monkeypatch: pytest.MonkeyPatch, server: http.server.ThreadingHTTPServer
):
    monkeypatch.setenv("ALLOW_PRIVATE_IMAGE_URLS", "true")
    get_settings.cache_clear()
    port = server.server_address[1]

    # A real connection to 127.0.0.1 on a test port, as with qa/pages in real mode.
    assert detector._download_image(f"http://127.0.0.1:{port}/image.jpg") == b"image-bytes"


def test_a_refused_url_gives_the_caller_no_reason(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    pytest.importorskip("PIL")
    monkeypatch.setenv("AI_MODE", "real")
    get_settings.cache_clear()

    result = detector.detect("http://169.254.169.254/latest/meta-data/")

    assert result.ai_probability == 0.0
    assert result.signals == [detector.DOWNLOAD_FAILED_SIGNAL]
    assert "non-public address (169.254.169.254)" in caplog.text
