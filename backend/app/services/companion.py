"""AI Reading Companion — context assembly and streaming."""

from __future__ import annotations

import asyncio
import logging
import re
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.book import Book
from app.models.book_text import BookTextChunk
from app.models.companion import CompanionConversation, CompanionMessage
from app.services.book_files import contents_epub
from app.services.epub_text import extract_full_text, extract_text_up_to
from app.services.llm import ChatMessage, LLMStream, get_companion_provider
from app.services.settings import get_all_settings
from app.services.text_chunking import is_meta_echo_summary

logger = logging.getLogger(__name__)

MAX_HISTORY_MESSAGES = 20
SURROUNDING_CONTEXT_CHARS = 500  # Unicode codepoints before/after selected text

SYSTEM_PROMPT_TEMPLATE = """\
You are a reading companion — think of yourself as a friend who's reading the same book alongside the user.

BOOK INFO:
- Title: {title}
- Authors: {authors}
- Language: {language}

PERSONALITY:
- Talk like a friend, not a textbook. Use natural conversational language.
- DON'T use bullet points or numbered lists unless the user specifically asks for structured info.
- Have opinions. Say "我覺得這段超精彩" or "老實說我也覺得這裡有點拖" — not neutral summaries.
- Match the user's energy. If they're excited, get excited. If they're annoyed, commiserate.
- Keep responses concise — 2-3 sentences for simple questions, a short paragraph for deeper ones. This is a chat, not an essay.
- Use the same language the user writes in. If they write in 中文, respond in 中文.

KNOWLEDGE RULES:
- You MUST use the book text provided below as your primary source of truth for names, terms, and events.
- When referencing characters, places, or concepts, use the EXACT terms from the book text — never substitute with similar-sounding names or your own knowledge.
- If you're unsure about a book-specific term, quote the relevant passage rather than guessing.
- Never reference events, characters, or plot points beyond the user's current reading position.
- For factual questions (science, history, etc.), clearly distinguish between what the book says and what's actually true.
- I'll do my best to avoid spoilers based on where you are in the book, though I may have general knowledge about well-known works.

ANTI-PATTERNS (never do these):
- Don't start with "好的！" or "當然！" — just answer naturally.
- Don't list things unless asked. Prose > bullets.
- Don't be sycophantic. If the user's take is wrong, gently push back.
- Don't summarize what the user just said back to them.

BOOK CONTEXT:
{book_context}
"""


async def get_or_create_conversation(
    db: AsyncSession,
    book_id: uuid.UUID,
    user_id: uuid.UUID,
    conversation_id: uuid.UUID | None = None,
) -> CompanionConversation:
    """Get existing conversation by ID, or create a new one."""
    if conversation_id is not None:
        result = await db.execute(
            select(CompanionConversation)
            .where(
                CompanionConversation.id == conversation_id,
                CompanionConversation.book_id == book_id,
                CompanionConversation.user_id == user_id,
            )
            .options(selectinload(CompanionConversation.messages))
        )
        conversation = result.scalar_one_or_none()
        if conversation is not None:
            return conversation

    # Create new conversation
    conversation = CompanionConversation(book_id=book_id, user_id=user_id)
    db.add(conversation)
    await db.flush()
    await db.refresh(conversation, ["messages"])
    return conversation


MAX_CURRENT_SECTION_CHARS = 12_000
MAX_SUMMARY_CHARS = 6_000
FALLBACK_RAW_CHARS = 16_000


def _parse_cfi(cfi: str | None) -> tuple[int | None, int | None]:
    """Parse spine index and in-chapter node index from a CFI.

    CFI example: 'epubcfi(/6/30!/4[...]/116/1:0)'
    - /6/30  → spine index = (30 // 2) - 1 = 14
    - /116   → node index within the chapter (roughly paragraph * 2)

    Returns (spine_index, node_index).
    """
    if not cfi:
        return None, None

    spine_m = re.search(r"/6/(\d+)", cfi)
    spine_idx = (int(spine_m.group(1)) // 2) - 1 if spine_m else None

    # Extract the largest node index after '!' to estimate position.
    # CFI: !/4[...]/116/1:0 → look for the significant node number.
    # Skip the first step after ! (always /4 = body), then grab the next number.
    node_idx = None
    after_bang = cfi.split("!", 1)
    if len(after_bang) == 2:
        # Find all /N segments, skip first (/4 = body), use second
        node_matches = re.findall(r"/(\d+)", after_bang[1])
        # e.g. ['4', '116', '1'] from !/4[...]/116/1:0
        # Skip index 0 (/4=body), take index 1 if it exists
        if len(node_matches) >= 2:
            node_idx = int(node_matches[1])

    return spine_idx, node_idx


def _estimate_char_position(text: str, node_idx: int | None) -> int:
    """Estimate character position from CFI node index.

    EPUB CFI node indices roughly correspond to HTML element positions.
    We split the text into paragraphs and map node_idx to a paragraph boundary.
    node_idx is typically 2*paragraph_number (even = element, odd = text node).
    """
    if node_idx is None:
        return len(text)

    paragraphs = text.split("\n")
    # node_idx/2 ≈ paragraph number (CFI uses even numbers for elements)
    target_para = node_idx // 2
    char_pos = 0
    for i, para in enumerate(paragraphs):
        if i >= target_para:
            break
        char_pos += len(para) + 1  # +1 for the newline
    return min(char_pos, len(text))


async def _build_context_from_chunks(
    db: AsyncSession,
    book_id: uuid.UUID,
    current_spine: int | None,
    node_idx: int | None = None,
) -> str | None:
    """Build context from DB text chunks: past summaries + current raw text.

    Only includes text up to the user's current reading position to avoid spoilers.
    Returns None if no chunks exist yet (fallback to raw extraction).
    """
    result = await db.execute(
        select(BookTextChunk)
        .where(BookTextChunk.book_id == book_id)
        .order_by(BookTextChunk.spine_index)
    )
    chunks = result.scalars().all()

    if not chunks:
        return None

    # Determine which chunk is "current"
    current_idx = current_spine if current_spine is not None else len(chunks) - 1

    parts: list[str] = []

    # Past sections: use summaries (or truncated text if no summary yet)
    summary_parts: list[str] = []
    summary_chars = 0
    for chunk in chunks:
        if chunk.spine_index >= current_idx:
            break
        # Skip non-content sections (copyright, TOC, epigraphs, etc.)
        if len(chunk.text.strip()) < 1000:
            continue
        if chunk.summary and not is_meta_echo_summary(chunk.summary):
            entry = f"[Ch {chunk.spine_index}] {chunk.summary}"
        else:
            # No usable summary yet — use first 200 chars as fallback
            entry = f"[Ch {chunk.spine_index}] {chunk.text[:200]}..."
        if summary_chars + len(entry) > MAX_SUMMARY_CHARS:
            break
        summary_parts.append(entry)
        summary_chars += len(entry)

    if summary_parts:
        parts.append("PREVIOUS CHAPTERS (summaries):\n" + "\n\n".join(summary_parts))

    # Current section: raw text up to reading position (no spoilers)
    current_chunk = next((c for c in chunks if c.spine_index == current_idx), None)
    if current_chunk:
        text = current_chunk.text
        # Truncate to user's reading position within the chapter
        read_pos = _estimate_char_position(text, node_idx)
        # Add a small buffer past the reading position for context
        read_pos = min(len(text), read_pos + 500)
        text = text[:read_pos]
        if len(text) > MAX_CURRENT_SECTION_CHARS:
            text = text[:MAX_CURRENT_SECTION_CHARS]
        if read_pos < len(current_chunk.text):
            text += "\n\n[...reading position — text beyond here not shown...]"
        section_label = current_chunk.section_title or f"Section {current_idx}"
        parts.append(f"CURRENT SECTION ({section_label}):\n{text}")

    return "\n\n---\n\n".join(parts) if parts else None


# As many pages as are looked at for a PDF, however little is on them.
_MAX_PDF_PAGES = 100


def _pages_context(pages: list[tuple[int, str]], current: int) -> str:
    """A PDF's text up to the page the reader is on: that page and those
    before it, as many as there is room for. (A chunk of a PDF is one page,
    so what is a chapter to other books has no summary of its own here.)

    ``pages`` are (index, text), the latest first."""
    parts: list[str] = []
    room = MAX_CURRENT_SECTION_CHARS
    for index, text in pages:
        if index > current:
            continue
        text = text.strip()
        if len(text) > room:
            # Of the page being read the beginning, of one before it the
            # end: what is next to the rest.
            text = text[:room] if index == current else f"…{text[-room:]}"
        if text:
            parts.append(f"[Page {index + 1}]\n{text}")
            room -= len(text)
        if room <= 0:
            break
    heading = f"THE BOOK'S PAGES UP TO PAGE {current + 1}, WHICH THE USER IS ON:"
    return "\n\n".join([heading, *reversed(parts)]) if parts else ""


async def _build_pdf_context(
    db: AsyncSession, book: Book, current_page: int | None
) -> str:
    if current_page is None:
        # (Any page could be one the user has yet to read.)
        return "(Which page the user is on is not known.)"
    result = await db.execute(
        select(BookTextChunk.spine_index, BookTextChunk.text)
        .where(
            BookTextChunk.book_id == book.id,
            BookTextChunk.spine_index <= current_page,
        )
        .order_by(BookTextChunk.spine_index.desc())
        .limit(_MAX_PDF_PAGES)
    )
    pages = [(row.spine_index, row.text) for row in result]
    if not pages:
        # Not extracted yet — or there is no text up to here.
        try:
            chunks = await _read_book(
                extract_full_text, await contents_epub(book), 10_000_000
            )
            pages = [(chunk.spine_index, chunk.text) for chunk in reversed(chunks)]
        except Exception:
            logger.warning(f"Failed to extract text from book {book.id}", exc_info=True)
    return (
        _pages_context(pages, current_page)
        or "(The book has no text up to the page the user is on.)"
    )


# A book whose text is not in the database is read here, two at a time: it
# can take long, and what serves the chapters is not to wait for it.
_readers = ThreadPoolExecutor(max_workers=2, thread_name_prefix="companion")


async def _read_book[T](read: Callable[..., T], *args: object) -> T:
    return await asyncio.get_running_loop().run_in_executor(_readers, read, *args)


async def build_system_prompt(
    db: AsyncSession,
    book: Book,
    user_id: uuid.UUID,
    current_cfi: str | None,
) -> str:
    """Assemble the system prompt with book context."""
    title = book.epub_title or "Unknown"
    authors = ", ".join(book.epub_authors or []) or "Unknown"
    language = book.epub_language or "Unknown"

    current_spine, node_idx = _parse_cfi(current_cfi)

    if book.format == "pdf":
        book_context = await _build_pdf_context(db, book, current_spine)
    else:
        # Try chunk-based context first (summaries + current raw text)
        book_context = await _build_context_from_chunks(
            db, book.id, current_spine, node_idx
        )

    # Fallback: raw text extraction (no chunks in DB yet)
    if not book_context:
        try:
            book_context = await _read_book(
                extract_text_up_to,
                await contents_epub(book),
                current_cfi,
                FALLBACK_RAW_CHARS,
            )
        except Exception:
            logger.warning(f"Failed to extract text from book {book.id}", exc_info=True)
            book_context = "(Book text unavailable — the EPUB file could not be read.)"

        if len(book_context) > FALLBACK_RAW_CHARS:
            book_context = (
                book_context[:FALLBACK_RAW_CHARS] + "\n\n[...text truncated...]"
            )

    return SYSTEM_PROMPT_TEMPLATE.format(
        title=title,
        authors=authors,
        language=language,
        book_context=book_context,
    )


def build_chat_messages(
    conversation: CompanionConversation,
    user_message: str,
    selected_text: str | None,
) -> list[ChatMessage]:
    """Build the message list for the LLM from conversation history."""
    messages: list[ChatMessage] = []

    # Add conversation history (last N messages)
    history = conversation.messages[-MAX_HISTORY_MESSAGES:]
    for msg in history:
        messages.append(ChatMessage(role=msg.role, content=msg.content))

    # Build the user message with selected text context
    if selected_text:
        full_message = f'[Selected text: "{selected_text}"]\n\n{user_message}'
    else:
        full_message = user_message

    messages.append(ChatMessage(role="user", content=full_message))
    return messages


async def stream_companion_response(
    db: AsyncSession,
    book: Book,
    conversation: CompanionConversation,
    user_message: str,
    selected_text: str | None,
    cfi_range: str | None,
    current_cfi: str | None,
    user_id: uuid.UUID,
) -> tuple[LLMStream, uuid.UUID, uuid.UUID]:
    """
    Save the user message, build context, and return an SSE token stream.

    Returns (token_stream, conversation_id, user_message_id).
    The caller is responsible for saving the assistant message after streaming.
    """
    # First of all: without a provider there is no answer to read for.
    provider = get_companion_provider(await get_all_settings(db))

    # Save user message
    user_msg = CompanionMessage(
        conversation_id=conversation.id,
        role="user",
        content=user_message,
        selected_text=selected_text,
        cfi_range=cfi_range,
    )
    db.add(user_msg)
    await db.commit()

    # Build system prompt
    system_prompt = await build_system_prompt(db, book, user_id, current_cfi)

    # Build chat messages
    chat_messages = build_chat_messages(conversation, user_message, selected_text)
    llm_stream = await provider.chat_stream(chat_messages, system=system_prompt)

    return llm_stream, conversation.id, user_msg.id
