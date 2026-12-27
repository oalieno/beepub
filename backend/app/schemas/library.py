import uuid
from datetime import datetime

from pydantic import BaseModel


class LibraryCreate(BaseModel):
    name: str
    description: str | None = None
    # Off: closed to the ordinary accounts there are, too.
    open_to_new_users: bool = True


class LibraryUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    # For accounts made from now on; the ones there are keep what they have.
    open_to_new_users: bool | None = None


class LibraryOut(BaseModel):
    id: uuid.UUID
    name: str
    description: str | None
    cover_image: str | None
    calibre_path: str | None = None
    open_to_new_users: bool
    created_by: uuid.UUID | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class LibraryListOut(LibraryOut):
    book_count: int = 0
    preview_book_ids: list[uuid.UUID] = []
