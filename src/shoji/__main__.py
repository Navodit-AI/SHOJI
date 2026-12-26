"""Run the proxy: `python -m shoji` (SHOJI_HOST and SHOJI_PORT choose where it listens)."""

import uvicorn

from shoji.app import create_app
from shoji.capture import configure_logging
from shoji.config import Settings


def main() -> None:
    configure_logging()
    settings = Settings()
    uvicorn.run(create_app(settings), host=settings.shoji_host, port=settings.shoji_port)


if __name__ == "__main__":
    main()
