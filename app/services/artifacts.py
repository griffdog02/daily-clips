"""Artifact bookkeeping: write file, checksum it, and record/replace the DB row."""

from __future__ import annotations

import hashlib
from pathlib import Path

from sqlalchemy.orm import Session

from app import __version__
from app.models import Artifact, Edition, utcnow
from app.settings import Config


def edition_dir(cfg: Config, edition: Edition) -> Path:
    path = cfg.output_dir / edition.run_date.isoformat()
    path.mkdir(parents=True, exist_ok=True)
    return path


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def record_artifact(session: Session, edition: Edition, type_: str, path: Path) -> Artifact:
    """Insert or replace the artifact row for this exact file (regeneration overwrites)."""
    checksum = sha256_file(path)
    existing = next((a for a in edition.artifacts if a.path == str(path)), None)
    art = existing or Artifact(edition=edition, type=type_, filename=path.name, path=str(path))
    art.checksum = checksum
    art.generator_version = __version__
    art.created_at = utcnow()
    session.add(art)
    return art


def write_text_artifact(session: Session, edition: Edition, type_: str, path: Path, text: str) -> Artifact:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return record_artifact(session, edition, type_, path)
