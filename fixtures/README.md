# Fixtures

Everything here is **synthetic**. Player names, quotes, bylines, and article text are invented for
testing and do not describe real events or people. URLs use real outlet domains only so that source
mapping can be exercised; the paths do not exist.

- `sample_feed.xml` – an RSS.app-style feed with 5 items: 2 qualifying articles, a Seahawks.com
  Mailbag (source title exclusion), a video (media exclusion), and an unapproved outlet.
- `articles/` – fixture "pages" for the 2 qualifying items, mapped by `articles/index.yaml`.
  `Title:` on the first line simulates the page headline; ad/newsletter lines exercise cleanup.
- `handoff_sample.json` – a version 1 handoff file built from the fictional fixture articles.
  The artifact's import is tested against this file. Real handoff files with live article text
  stay out of Git.
