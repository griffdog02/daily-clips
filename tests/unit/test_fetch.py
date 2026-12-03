import httpx

from app.services.fetch import Fetcher
from app.settings import CollectionSection


def make(routes):
    def handler(req):
        status, body = routes.get(str(req.url), (404, ""))
        return httpx.Response(status, text=body)
    return Fetcher(CollectionSection(), client=httpx.Client(transport=httpx.MockTransport(handler)), min_interval=0)


def test_robots_disallow_is_respected():
    f = make({"https://a.test/robots.txt": (200, "User-agent: *\nDisallow: /private"),
              "https://a.test/private/x": (200, "secret")})
    r = f.get("https://a.test/private/x")
    assert not r.ok and "robots.txt" in r.error and not r.blocked


def test_block_codes_are_flagged_for_browser_retry():
    f = make({"https://a.test/x": (402, "pay")})
    r = f.get("https://a.test/x")
    assert not r.ok and r.blocked and "402" in r.error


def test_js_wall_detected():
    f = make({"https://a.test/x": (200, "<html>Please enable JS and disable any ad blocker</html>")})
    r = f.get("https://a.test/x")
    assert not r.ok and r.blocked


def test_ok_page():
    f = make({"https://a.test/x": (200, "<html>" + "news " * 5000 + "</html>")})
    assert f.get("https://a.test/x").ok


def test_robots_can_be_disabled():
    f = make({"https://a.test/robots.txt": (200, "User-agent: *\nDisallow: /"), "https://a.test/x": (200, "ok " * 9000)})
    f.cfg = CollectionSection(respect_robots_txt=False)
    assert f.get("https://a.test/x").ok
