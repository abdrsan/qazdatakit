"""Transport contract tests over httpx.MockTransport: retries, redirects, cache."""

import httpx
import pytest

from qazdatakit import FetchError
from qazdatakit.transport import Transport


def _transport(handler, **kw):
    return Transport(
        timeout=5,
        retries=kw.get("retries", 2),
        ttl=kw.get("ttl", 0),
        transport=httpx.MockTransport(handler),
    )


def test_retry_then_success():
    calls = {"n": 0}

    def handler(req):
        calls["n"] += 1
        return httpx.Response(500 if calls["n"] < 3 else 200, content=b"ok")

    t = _transport(handler)
    assert t.read("https://example.com/x") == b"ok"
    assert calls["n"] == 3


def test_no_retry_on_404():
    calls = {"n": 0}

    def handler(req):
        calls["n"] += 1
        return httpx.Response(404)

    t = _transport(handler)
    with pytest.raises(FetchError, match="404"):
        t.read("https://example.com/x")
    assert calls["n"] == 1


def test_retry_exhausted():
    def handler(req):
        return httpx.Response(503)

    t = _transport(handler, retries=1)
    with pytest.raises(FetchError):
        t.read("https://example.com/x")


def test_external_redirect_refused():
    def handler(req):
        return httpx.Response(302, headers={"location": "https://evil.example/x"})

    t = _transport(handler)
    with pytest.raises(FetchError, match="Refused external redirect"):
        t.read("https://example.com/x")


def test_same_host_https_redirect_allowed():
    def handler(req):
        if req.url.path == "/x":
            return httpx.Response(302, headers={"location": "/y"})
        return httpx.Response(200, content=b"ok")

    t = _transport(handler)
    assert t.read("https://example.com/x") == b"ok"


def test_ttl_cache():
    calls = {"n": 0}

    def handler(req):
        calls["n"] += 1
        return httpx.Response(200, content=b"v")

    t = _transport(handler, ttl=60)
    assert t.read("https://example.com/x") == b"v"
    assert t.read("https://example.com/x") == b"v"
    assert calls["n"] == 1


def test_invalid_settings():
    with pytest.raises(ValueError):
        _transport(lambda r: httpx.Response(200), retries=9)


@pytest.mark.parametrize(
    "directive",
    ["no-store", "No-Cache", "max-age=0", "max-age=bad", "max-age=9, max-age=5"],
)
def test_cache_restrictions(directive):
    t = _transport(
        lambda req: httpx.Response(
            200, headers={"Cache-Control": directive}, content=b"x"
        ),
        ttl=90,
    )
    assert t.read("https://example.com/x") == b"x"
    assert not t.cache


def test_cache_expiry_and_provenance(monkeypatch):
    now = 100
    monkeypatch.setattr("qazdatakit.transport.monotonic", lambda: now)
    bodies = iter([b"first", b"second"])
    t = _transport(
        lambda req: httpx.Response(
            200,
            headers={"Cache-Control": "public, max-age=10", "Age": "7"},
            content=next(bodies),
        ),
        ttl=60,
    )
    url = "https://example.com/x"
    assert t.read(url) == b"first"
    received = t.requests.pop(url)
    now += 2
    assert t.read(url) == b"first" and t.requests[url] == received
    now += 1
    assert t.read(url) == b"second"


def test_cache_byte_budget_and_recency(monkeypatch):
    monkeypatch.setattr("qazdatakit.transport.CACHE_BYTES", 4)
    t = _transport(lambda req: httpx.Response(200, content=b"xx"), ttl=60)
    for key in "abac":
        t.read("https://example.com/" + key)
    assert list(t.cache) == ["https://example.com/a", "https://example.com/c"]


def test_partial_response_rejected():
    t = _transport(lambda req: httpx.Response(206, content=b"partial"), ttl=60)
    with pytest.raises(FetchError, match="206"):
        t.read("https://example.com/x")
    assert not t.cache and not t.requests


@pytest.mark.parametrize(
    "settings", [{"retries": 1.5}, {"ttl": float("inf")}, {"timeout": float("nan")}]
)
def test_invalid_limits(settings):
    with pytest.raises(ValueError):
        Transport(transport=None, **({"timeout": 5, "ttl": 0, "retries": 1} | settings))


def test_redirect_loop_has_one_budget(monkeypatch):
    pauses = []
    monkeypatch.setattr("qazdatakit.transport.sleep", pauses.append)
    t = _transport(lambda req: httpx.Response(302, headers={"location": "/loop"}))
    with pytest.raises(FetchError, match="Too many redirects"):
        t.read("https://example.com/loop")
    assert not pauses


def test_timeout_then_rate_limit_then_success(monkeypatch):
    pauses = []
    monkeypatch.setattr("qazdatakit.transport.sleep", pauses.append)

    def serve(req):
        if not pauses:
            raise httpx.ReadTimeout("timeout", request=req)
        if len(pauses) == 1:
            return httpx.Response(429, headers={"Retry-After": "3"})
        return httpx.Response(200, content=b"ok")

    t = _transport(serve, ttl=60)
    assert t.read("https://example.com/x") == b"ok"
    assert pauses == [0.5, 3]


def test_expired_cache_cannot_mask_failed_refresh(monkeypatch):
    now = 0
    monkeypatch.setattr("qazdatakit.transport.monotonic", lambda: now)
    statuses = iter([200, 503])
    t = _transport(
        lambda req: httpx.Response(next(statuses), content=b"ok"), ttl=1, retries=0
    )
    url = "https://example.com/x"
    assert t.read(url) == b"ok"
    now = 1
    with pytest.raises(FetchError):
        t.read(url)
    assert not t.cache


def test_blocked_url_cannot_publish_late_or_block_other_urls():
    from threading import Event

    release = Event()

    def serve(req):
        if req.url.path == "/slow":
            release.wait(3)
        return httpx.Response(200, content=b"body")

    t = Transport(5, 0, 60, httpx.MockTransport(serve), request_budget=0.15)
    url = "https://example.com/slow"
    try:
        with t.batch():
            with pytest.raises(FetchError, match="deadline"):
                t.read(url)
            with pytest.raises(FetchError, match="Earlier failure"):
                t.read(url)
            assert t.read("https://example.com/fast") == b"body"
        with pytest.raises(FetchError, match="pending"):
            t.read(url)
    finally:
        release.set()
        for worker in t._pending.values():
            worker.join(2)
        t.http.close()
    assert url not in t.cache and url not in t.requests


def test_batch_deadline_and_recovery(monkeypatch):
    now = 0
    monkeypatch.setattr("qazdatakit.transport.monotonic", lambda: now)
    calls = []

    def serve(req):
        calls.append(req.url.path)
        return httpx.Response(200, content=b"ok")

    t = Transport(5, 1, 0, httpx.MockTransport(serve), batch_budget=2)
    with t.batch():
        assert t.read("https://example.com/1") == b"ok"
        now = 2
        with t.batch(), pytest.raises(FetchError, match="Batch deadline"):
            t.read("https://example.com/2")
    assert t.read("https://example.com/2") == b"ok"
    assert calls == ["/1", "/2"]


def test_no_retry_beyond_deadline():
    t = Transport(
        5,
        2,
        0,
        httpx.MockTransport(
            lambda _: httpx.Response(429, headers={"Retry-After": "5"})
        ),
        request_budget=1,
    )
    with pytest.raises(FetchError, match="Retry exceeds"):
        t.read("https://example.com/retry")


def test_shared_resource_failure_reported_per_dataset(monkeypatch):
    from qazdatakit import Kazakhstan

    calls = []

    def serve(req):
        calls.append(req.url)
        return httpx.Response(503)

    with Kazakhstan(transport=httpx.MockTransport(serve), retries=0) as kz:
        series = [d for d in kz.sources() if d.source == "OWID Energy"]
        monkeypatch.setattr(kz, "sources", lambda: series)
        reports = kz.health_all()
        assert len(calls) == 1 and len(reports) == len(series) > 1
        assert all(
            not r["available"] and r["status"] == "fetch_failed" for r in reports
        )
        assert not kz.health(series[0].id)["available"]
        assert len(calls) == 2


def test_parsed_response_refresh(monkeypatch):
    now = 100
    monkeypatch.setattr("qazdatakit.transport.monotonic", lambda: now)
    bodies = iter([b"first", b"second"])
    t = _transport(lambda req: httpx.Response(200, content=next(bodies)), ttl=10)
    url = "https://example.com/x"
    try:
        assert t.read_parsed(url, bytes.decode) == "first"
        assert t.read_parsed(url, len) == 5
        now += 11
        assert t.read_parsed(url, len) == 6
        assert t.read_parsed(url, bytes.decode) == "second"
    finally:
        t.http.close()
