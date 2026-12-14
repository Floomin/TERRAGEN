"""FastAPI entry point; the only interface between UI and core (NFR-7)."""

from __future__ import annotations

from fastapi import FastAPI

from terragen import __version__


def create_app() -> FastAPI:
    app = FastAPI(title="TerraGen", version=__version__)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    return app


app = create_app()
