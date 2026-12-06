import io
import json

import pytest

from desktop_bridge import public_url


class Reply(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def serve(monkeypatch, bodies):
    calls = []

    def urlopen(url, timeout):
        calls.append(url)
        body = bodies.pop(0) if len(bodies) > 1 else bodies[0]
        if isinstance(body, Exception):
            raise body
        return Reply(json.dumps(body).encode())

    monkeypatch.setattr(public_url.urllib.request, "urlopen", urlopen)
    return calls


def test_plain_url_needs_no_tunnel():
    assert public_url.resolve({"BRIDGE_PUBLIC_URL": "https://a.example/"}) == ("https://a.example", None)
    assert public_url.resolve({}) == ("http://localhost:8080", None)


def test_waits_for_quick_tunnel_hostname(monkeypatch):
    monkeypatch.setattr(public_url.time, "sleep", lambda s: None)
    source = "http://tunnel-quick:2000/quicktunnel"
    calls = serve(monkeypatch, [OSError("down"), {"hostname": ""}, {"hostname": "Bright-Cat.trycloudflare.com"}])
    url, quick = public_url.resolve({"BRIDGE_PUBLIC_URL_FROM": source, "BRIDGE_PUBLIC_URL": "http://localhost:8080"})
    assert (url, quick) == ("https://bright-cat.trycloudflare.com", source)
    assert calls == [source] * 3


@pytest.mark.parametrize("hostname", ["evil.example", "x.trycloudflare.com.evil.example", "a b.trycloudflare.com"])
def test_rejects_anything_but_a_quick_tunnel_host(monkeypatch, hostname):
    serve(monkeypatch, [{"hostname": hostname}])
    assert public_url._quick_hostname("http://tunnel-quick:2000/quicktunnel") is None


def test_gives_up_with_guidance(monkeypatch):
    serve(monkeypatch, [OSError("down")])
    monkeypatch.setattr(public_url.time, "sleep", lambda s: None)
    with pytest.raises(SystemExit, match="tunnel-quick"):
        public_url.wait_for_quick_tunnel("http://tunnel-quick:2000/quicktunnel", deadline_seconds=0)


def test_source_must_be_local_http():
    with pytest.raises(SystemExit):
        public_url.resolve({"BRIDGE_PUBLIC_URL_FROM": "file:///etc/passwd"})


def test_records_address(tmp_path):
    public_url.record(tmp_path, "https://a.example")
    assert (tmp_path / "state" / "public-url").read_text() == "https://a.example\n"


def test_watch_restarts_on_new_hostname(monkeypatch):
    monkeypatch.setattr(public_url.time, "sleep", lambda s: None)
    serve(monkeypatch, [{"hostname": "one.trycloudflare.com"}, {"hostname": "two.trycloudflare.com"}])
    exits = []
    thread = public_url.watch_quick_tunnel(
        "http://tunnel-quick:2000/quicktunnel", "https://one.trycloudflare.com", exit=exits.append
    )
    thread.join(timeout=5)
    assert exits == [public_url.RESTART_EXIT_CODE]


def test_startup_warnings_never_include_the_token():
    from desktop_bridge.app import startup_warnings

    assert startup_warnings("http://localhost:8080", "short") == []
    weak = startup_warnings("https://a.example", "short-token")
    assert len(weak) == 1 and "short-token" not in weak[0]
    assert startup_warnings("https://a.example", "x" * 40) == []
    assert "not HTTPS" in startup_warnings("http://a.example", "x" * 40)[0]
