"""Small helpers shared by the integration test modules."""

from pathlib import Path

from httpx import AsyncClient

from app.config import settings
from tests.factories.epub import build_epub


def stored_files() -> set[Path]:
    """Every file the server keeps for its books right now."""
    return {
        path
        for directory in (settings.books_dir, settings.covers_dir)
        for path in Path(directory).rglob("*")
        if path.is_file()
    }


async def create_library(client: AsyncClient, name: str = "Main") -> str:
    response = await client.post("/api/libraries", json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def upload_epub(client: AsyncClient, library_id: str, **epub_kwargs) -> dict:
    epub = build_epub(**epub_kwargs)
    response = await client.post(
        "/api/books",
        files={"file": ("book.epub", epub, "application/epub+zip")},
        data={"library_id": library_id},
    )
    assert response.status_code == 201, response.text
    return response.json()
