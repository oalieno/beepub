"""A status or favorite belongs to the edition it was set on

Marking one edition of a Work used to write the same status (and the
same favorite) to every other edition of it. "My books" now lists each
edition by itself, so those copies would all show up as books the
reader had picked.

A copy carries the very stamp of the row it was copied from. Of the
rows of one reader and one Work that share a value and its stamp, one is
kept: for a finished book the edition read furthest, otherwise the one
read last; where none was opened, the primary. The others lose the copied
value only. Progress, highlights, ratings and notes are not touched.

The cleared rows are stamped now: a device still holding the copy would
otherwise send it back.

Revision ID: 071
Revises: 070
"""

from alembic import op

revision = "071"
down_revision = "070"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        WITH ranked AS (
            SELECT i.user_id, i.book_id,
                row_number() OVER (
                    PARTITION BY i.user_id, b.work_id, i.reading_status,
                        i.started_at, i.finished_at, i.status_updated_at
                    ORDER BY
                        CASE WHEN i.reading_status = 'read'
                            THEN (i.reading_progress->>'percentage')::float
                        END DESC NULLS LAST,
                        i.reading_progress->>'last_read_at' DESC NULLS LAST,
                        (w.primary_book_id = b.id) DESC NULLS LAST,
                        b.created_at DESC,
                        b.id
                ) AS place
            FROM user_book_interactions i
            JOIN books b ON b.id = i.book_id
            JOIN works w ON w.id = b.work_id
            WHERE i.reading_status IS NOT NULL
              AND i.status_updated_at IS NOT NULL
        )
        UPDATE user_book_interactions i
        SET reading_status = NULL, started_at = NULL, finished_at = NULL,
            status_updated_at = now()
        FROM ranked r
        WHERE r.user_id = i.user_id AND r.book_id = i.book_id AND r.place > 1
    """)
    op.execute("""
        WITH ranked AS (
            SELECT i.user_id, i.book_id,
                row_number() OVER (
                    PARTITION BY i.user_id, b.work_id, i.favorite_updated_at
                    ORDER BY
                        i.reading_progress->>'last_read_at' DESC NULLS LAST,
                        (w.primary_book_id = b.id) DESC NULLS LAST,
                        b.created_at DESC,
                        b.id
                ) AS place
            FROM user_book_interactions i
            JOIN books b ON b.id = i.book_id
            JOIN works w ON w.id = b.work_id
            WHERE i.is_favorite AND i.favorite_updated_at IS NOT NULL
        )
        UPDATE user_book_interactions i
        SET is_favorite = false, favorite_updated_at = now()
        FROM ranked r
        WHERE r.user_id = i.user_id AND r.book_id = i.book_id AND r.place > 1
    """)


def downgrade() -> None:
    # The copies are not put back: the older version reads a Work's status
    # from whichever edition has one.
    pass
