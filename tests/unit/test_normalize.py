from app.services.normalize import canonicalize_url, host_of, normalize_title


def test_canonical_strips_tracking_www_fragment_and_slash():
    url = "HTTP://www.SeattleTimes.com/sports/seahawks/story/?utm_source=rss&b=2&a=1&fbclid=x#comments"
    assert canonicalize_url(url) == "https://seattletimes.com/sports/seahawks/story?a=1&b=2"


def test_canonical_is_idempotent():
    url = "https://www.espn.com/nfl/story/_/id/1/x/"
    once = canonicalize_url(url)
    assert canonicalize_url(once) == once


def test_host_of():
    assert host_of("https://www.seahawkswire.usatoday.com/x") == "seahawkswire.usatoday.com"


def test_normalize_title():
    assert normalize_title("  Seahawks’ Rookie — Pass-Rusher!! ") == "seahawks rookie pass rusher"
