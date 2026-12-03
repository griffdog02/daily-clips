"""Open the dedicated Daily Clips Edge profile so PR can sign in to publishers.

    python -m app.jobs.publisher_signin

The app never sees passwords: Edge stores its own session cookies in app.browser_profile_dir.
Close the Edge window when finished.
"""

from __future__ import annotations

from app.services.browser import open_signin_window, playwright_installed
from app.services.sources import load_source_entries
from app.settings import get_config


def main() -> int:
    cfg = get_config()
    if not playwright_installed():
        print(r"Browser support isn't installed. Run scripts\install.ps1 first.")
        return 1
    entries = load_source_entries(cfg.sources_path)
    urls = [e.homepage_url for e in entries if e.homepage_url and (e.requires_auth or e.retrieval == "browser")]
    urls += [e.homepage_url for e in entries if e.homepage_url and e.homepage_url not in urls]
    print(f"Opening Edge with {len(urls)} publisher tabs (profile: {cfg.browser_profile_dir}).")
    print("Sign in where needed, then close the Edge window.")
    open_signin_window(cfg, urls)
    print("Saved. Paywalled articles will now be retrieved with this session.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
