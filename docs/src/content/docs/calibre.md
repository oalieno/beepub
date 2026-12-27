---
title: Calibre
description: Link an existing Calibre library to BeePub, how later changes in Calibre arrive, and what a linked library cannot do.
---

BeePub can link a Calibre library you already have. It reads the books where
they are and never writes to Calibre's folder.

Books that Calibre has in EPUB or PDF format are read, the EPUB if a book has
both. If a book exists in other formats only, convert it to EPUB in Calibre
first.

## Link a library

1. In the folder with `docker-compose.yml`, create a
   `docker-compose.override.yml` that mounts the Calibre library, the folder
   containing `metadata.db`, read-only into `backend` and `worker`:

   ```yaml
   services:
     backend:
       volumes:
         - /path/to/calibre:/calibre:ro
     worker:
       volumes:
         - /path/to/calibre:/calibre:ro
   ```

   `/path/to/calibre` is where the library is on the server. If it is on
   another computer, mount that folder on the server first.

2. Run `docker compose up -d` to apply the change.

3. Open **Admin → Calibre** and select the link icon beside the library. Enter
   a **Library Name** and choose one of these:

   - **Sync**: the books stay in Calibre's folder and follow its changes.
   - **Copy into BeePub**: the book files are copied into BeePub. The result is
     an ordinary library that no longer follows Calibre.

   To keep the library private, turn off **New accounts can see this library**.
   Only admins see it then: see
   [Choose who sees a library](/install/#choose-who-sees-a-library).

4. Select **Link & Sync** or **Link & Copy**. Progress is shown on the same
   page. A large library takes a while.

In Portainer or another compose interface, edit the stack definition instead:
`backend` and `worker` each have a line for Calibre that is commented out.
Uncomment both and enter the path.

### Link several libraries

Mount each library as a subfolder of `/calibre`, in both `backend` and
`worker`, and link them one by one:

```yaml
volumes:
  - /path/to/novels:/calibre/novels:ro
  - /path/to/comics:/calibre/comics:ro
```

If all of them are in one folder, mount that folder. BeePub looks for libraries
in `/calibre` and one level below it.

Do not change the path inside the container once a library is linked, or BeePub
can no longer read its books. If you may add another library later, mount the
first one as a subfolder from the start.

## Later changes in Calibre

For a library linked with **Sync**, BeePub checks once a minute whether Calibre
has changed, and updates:

- Books you add
- Title, authors, publisher, publication date, ISBN, description, series, tags
  and cover
- Book files you edit or convert again
- Books you delete: a book deleted in Calibre is also removed from BeePub, with
  every user's reading progress, highlights and notes for it

If the Calibre library cannot be read for a while, for example because a network
folder is not mounted, no books are removed.

To stop automatic updates, turn off **Auto** for the library under **Admin →
Calibre**. To update by hand at any time, select the sync icon beside the
library, or **Sync all now**.

## Differences from other libraries

Books in a linked library can be read, highlighted, searched, put on shelves and
downloaded over [OPDS](/e-readers/) like any other. Book details and covers you
change in BeePub are kept in BeePub and not written back to Calibre.

In a library linked with **Sync**, the files are managed by Calibre, so in
BeePub you cannot:

- Upload books to it, or import them from an OPDS catalog
- Move or delete its books
- Convert its books from Simplified to Traditional Chinese

If you need any of these, use the icon beside the library under **Admin →
Calibre** (**Make it a BeePub library…**) to copy the book files into BeePub.
Reading progress and highlights stay. The library then stops following Calibre,
and this cannot be undone.

To unlink a library, delete it in BeePub. Calibre's files are not touched, but
the reading progress and highlights in that library are deleted.

A [backup](/backup/) of BeePub does not include the book files of libraries
linked with **Sync**. Back up Calibre's folder separately.
