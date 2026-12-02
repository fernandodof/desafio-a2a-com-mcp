"""Sobe o servidor MCP em http://127.0.0.1:7301/mcp."""

import uvicorn

from . import config
from .app import criar_app


def main() -> None:
    uvicorn.run(criar_app(), host=config.HOST, port=config.PORTA, log_level="warning")


if __name__ == "__main__":
    main()
