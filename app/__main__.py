"""`python -m app` starts the web server on the configured host/port."""

import uvicorn

from app.settings import get_config


def main() -> None:
    cfg = get_config()
    uvicorn.run("app.main:app", host=cfg.app.bind_host, port=cfg.app.bind_port, log_level="info")


if __name__ == "__main__":
    main()
