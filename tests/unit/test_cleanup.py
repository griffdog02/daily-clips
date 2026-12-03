from app.services.cleanup import clean_body, extraction_warnings, iter_blocks, word_count

RAW = """Intro paragraph line one
continues here.

Advertisement

## A subhead

> "A quote," he said.

- item one
- item two

Sign up for our Seahawks newsletter for daily updates
Share this article

Final paragraph."""


def test_clean_body_removes_boilerplate_keeps_structure():
    body = clean_body(RAW)
    assert "Advertisement" not in body
    assert "newsletter" not in body.lower()
    assert "Share this" not in body
    kinds = [k for k, _ in iter_blocks(body)]
    assert kinds == ["paragraph", "heading", "quote", "list", "paragraph"]
    assert dict(iter_blocks(body))["list"] == ["item one", "item two"]


def _warn(raw="x", body=None, **kw):
    params = dict(raw=raw, body=body if body is not None else clean_body(raw), feed_title="T", page_title="T",
                  author="A", published_present=True, short_threshold=250)
    params.update(kw)
    return extraction_warnings(**params)


def test_short_body_warning():
    w = _warn("Only a few words here.")
    assert any("Short article" in x for x in w)


def test_long_clean_body_has_no_warnings():
    raw = ("word " * 300).strip() + "."
    assert _warn(raw) == []


def test_login_page_detected():
    assert any("Login" in x for x in _warn("Already a subscriber? Log in to continue reading."))


def test_title_mismatch_and_missing_metadata():
    w = _warn(("word " * 300) + ".", page_title="Different headline", author=None, published_present=False)
    assert any("Title mismatch" in x for x in w)
    assert "No byline found" in w and "No publication date found" in w


def test_truncation_warning():
    assert any("truncated" in x for x in _warn(("word " * 300) + "and then the"))


def test_word_count_ignores_markers():
    assert word_count("## Two words\n\n- one\n- two") == 4
