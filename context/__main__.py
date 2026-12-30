"""Serve the context layer on this computer: uv run -m context."""

from context.server import build_server

if __name__ == "__main__":
    build_server().run(transport="streamable-http")
