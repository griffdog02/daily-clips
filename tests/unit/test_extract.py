"""Extraction fallbacks for pages the strict pass can't read (KING 5)."""

import json

from app.services.cleanup import word_count
from app.services.extract import extract_article, feed_article_body

PARAS = [f"The Seahawks practiced in Renton on day {i} and coaches said the injured players are close to returning."
         for i in range(12)]


def test_structured_article_text_is_used_when_the_page_body_is_empty():
    ld = json.dumps({"@type": "NewsArticle", "headline": "Seahawks practice", "articleBody": "\n\n".join(PARAS)})
    html = (f"<html><head><title>Seahawks practice</title><script type='application/ld+json'>{ld}</script></head>"
            "<body><div id='root'></div></body></html>")
    ex = extract_article(html, "https://www.king5.com/article/1")
    assert word_count(ex.body) > 150 and ex.body.count("\n\n") == 11


def test_paragraphs_in_separate_blocks():
    blocks = "".join(f"<div class='article__section article__section_type_text'><p>{p}</p></div>" for p in PARAS)
    html = f"<html><body><div class='article__body'>{blocks}</div></body></html>"
    assert word_count(extract_article(html, "https://www.king5.com/article/2").body) > 150


def test_feed_article_body_keeps_structure_and_drops_wordpress_footer():
    html = ("<p>First &amp; best.</p><h3>Notes</h3><ul><li>One</li><li>Two</li></ul><blockquote><p>Quote.</p>"
            "</blockquote><p>The post <a>Title</a> appeared first on <a>Seattle Sports</a>.</p>")
    assert feed_article_body(html) == "First & best.\n\n## Notes\n\n- One\n- Two\n\n> Quote."
