import uuid
from datetime import datetime

from pydantic import BaseModel

from app.schemas.book import BookOut, BookWithInteractionOut


class BookTagOut(BaseModel):
    id: uuid.UUID
    tag: str
    category: str
    source: str
    confidence: float
    created_at: datetime

    model_config = {"from_attributes": True}


class CuratedTagOut(BaseModel):
    tag: str
    label: str
    label_hans: str
    category: str


class TagWithCount(BaseModel):
    tag: str
    label: str
    label_hans: str
    category: str
    book_count: int


class SimilarBookOut(BookOut):
    similarity_score: float
    cosine_similarity: float | None = None


class TagBrowseSection(BaseModel):
    tag: str
    label: str
    label_hans: str
    category: str
    book_count: int
    books: list[BookWithInteractionOut]
