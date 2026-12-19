<p align="center">
  <img src="frontend/static/logo.png" alt="" width="120">
</p>

<h1 align="center">BeePub</h1>

<p align="center">
  A self-hosted ebook library and reader, with vertical and horizontal Chinese
  text.
</p>

<p align="center">
  <a href="https://github.com/oalieno/beepub/releases"><img src="https://img.shields.io/github/v/release/oalieno/beepub?color=c8963e" alt="Release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/oalieno/beepub?color=6b5a3e" alt="License: AGPL-3.0"></a>
  <a href="https://demo.beepub.app"><img src="https://img.shields.io/badge/demo-demo.beepub.app-2f6f5e" alt="Live demo"></a>
</p>

<p align="center">
  <a href="https://demo.beepub.app">Live demo</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#features">Features</a> ·
  <a href="README.zh-TW.md">繁體中文</a>
</p>

<p align="center">
  <img src="docs/src/assets/screenshots/hero.webp" alt="BeePub: the library on a desktop, a vertical Chinese book in the reader, and an English book with a highlight on a phone">
</p>

BeePub keeps your ebooks on your own server and reads them in any browser,
on an iPhone or iPad, or on an e-reader through OPDS and KOReader sync. It
is a modern alternative to calibre-web, and works just as well for people
who have never used Calibre.

## Features

### Strong Chinese support

- Vertical text (直排) with the right punctuation, in books that ask for it
- A horizontal/vertical switch for each book
- Search that finds Traditional and Simplified characters alike
- Simplified books converted to Traditional when you ask, highlights
  included
- TXT novels in UTF-8, GBK or Big5, split into chapters on upload
- Book data from 博客來, 金石堂, Readmoo and Pubu, next to Google Books,
  Open Library, Goodreads and Hardcover
- Interface in 繁體中文, 简体中文 and English

### Automatic conversion

Upload **EPUB, MOBI, AZW3, TXT or CBZ**. Everything becomes EPUB on the way
in, so a Kindle book gets the same highlights, search, offline reading and
KOReader sync as any other. The original file is kept.

### Fast with large libraries

Tested with a library of over 50,000 books. Built on PostgreSQL, with
indexes and queries tuned for browsing and search: the server answers a
library page in about 20 ms and most searches within 50 ms.

### Devices and integrations

- **iOS app (coming soon)** for iPhone and iPad: download books and read
  offline, or keep a library on the device without a server
- **KOReader**: reading progress syncs through BeePub's own server
- **OPDS**: browse and download from any reader app, or add other OPDS
  catalogs to BeePub
- **Calibre**: link an existing library. BeePub only ever reads it, so your
  files and `metadata.db` stay as they are

### AI (optional)

BeePub works fully without it. MCP needs no key; the rest uses your own key
for Gemini or any OpenAI-compatible API.

- Connect Claude and other assistants to your library over
  [MCP](#ai-assistants-mcp); chapter summaries stop where you stopped
- A reading companion to ask about the book you are in
- Automatic tags, chapter summaries and illustrations
- Semantic search and similar-book recommendations

### Reading and library management

- **Reading**: pages or continuous scroll, page curl, highlights and notes,
  your own choice of typeface, dark mode, reading streaks
- **Organizing**: several libraries with per-user access, shelves, series,
  tags, batch editing, duplicate finder, physical books
- **Editions**: several editions of a work show as one book, each with its
  own progress

## Try it

**[demo.beepub.app](https://demo.beepub.app)**: sign in with one click on
the login page (`demo` / `demodemo`). The demo library has about forty
public-domain books in English and Chinese, some set vertically. It resets
every 6 hours.

## Screenshots

<table>
  <tr>
    <td width="50%"><img src="docs/src/assets/screenshots/vertical.webp" alt="A vertical Chinese book with a highlight"></td>
    <td width="50%"><img src="docs/src/assets/screenshots/english.webp" alt="An English book with a highlight"></td>
  </tr>
  <tr>
    <td><img src="docs/src/assets/screenshots/library.webp" alt="A library in grid view"></td>
    <td><img src="docs/src/assets/screenshots/dark.webp" alt="The reader in dark mode"></td>
  </tr>
  <tr>
    <td><img src="docs/src/assets/screenshots/discover.webp" alt="Recommendations on the Discover page"></td>
    <td><img src="docs/src/assets/screenshots/highlights.webp" alt="All highlights and notes in one place"></td>
  </tr>
</table>

<p align="center">
  <img src="docs/src/assets/screenshots/phones.webp" alt="Home, a vertical book and a book page on a phone" width="85%">
</p>

## Quick start

One file, one command, no required configuration. Every service runs from
prebuilt multi-arch (amd64/arm64) images on GHCR.

```bash
mkdir beepub && cd beepub
curl -LO https://raw.githubusercontent.com/oalieno/beepub/main/docker-compose.yml
docker compose up -d
```

Open `http://localhost` and register. The first account becomes the admin.
A JWT secret is generated on first start and kept in the `data` volume, and
the database is only reachable inside the compose network.

Using Portainer, Synology Container Manager or another compose UI? Paste
`docker-compose.yml` as the stack definition; it refers to no other files.

To change the port, secrets or version, download the example env file next
to the compose file and uncomment what you need:

```bash
curl -Lo .env https://raw.githubusercontent.com/oalieno/beepub/main/.env.example
```

To pin a release instead of tracking `latest`, set
`BEEPUB_VERSION=0.18.0` in `.env`. To upgrade:

```bash
docker compose pull && docker compose up -d
```

Migrations run on start and only go forward, so
[take a backup first](#data-and-backups).

### Building from source

Every service also has a build context, so the same compose file builds
the images locally:

```bash
git clone https://github.com/oalieno/beepub.git && cd beepub
docker compose up -d --build
```

## Setup guides

### Importing a Calibre library

Mount your Calibre library (the folder containing `metadata.db`) read-only
into the `backend` and `worker` services; both have a commented-out line
ready in `docker-compose.yml`:

```yaml
volumes:
  # ...existing volumes...
  - /path/to/calibre:/calibre:ro
```

Restart the stack, open **Admin → Calibre**, and import the library it
finds. Books are read in place from the mount, BeePub never writes to your
Calibre library, and a periodic sync picks up books you add or change in
Calibre later. To serve several libraries, mount each one as a subfolder of
`/calibre`.

### E-readers: OPDS and KOReader sync

Any OPDS client (KOReader, Readest, Foliate, Cantook and most e-reader
apps) can browse, search and download your library:

```
Catalog URL:  https://<your-host>/opds
Credentials:  your BeePub username and password (HTTP Basic)
```

KOReader can also sync reading progress through BeePub. In KOReader open
**Tools → Progress sync → Custom sync server** and set:

```
Server:       https://<your-host>/kosync
Username:     your BeePub username
Password:     your BeePub password
```

Progress syncs between KOReader devices with exact positions, and books
matched to your library show the e-reader progress in BeePub too. Log in to
the web UI once after upgrading to enable sync for accounts created on
older versions. Matching uses KOReader's default _binary_ checksum, so
download the book through OPDS and both sides have the same file.

### AI assistants: MCP

BeePub ships an MCP (Model Context Protocol) server, so AI assistants can
work with _your_ library: search books by fuzzy titles, keywords or tags,
find passages in the full text, read chapters, recap a book up to where you
stopped, and pull your highlights and notes.

Create an API token under **Profile → API Tokens**. The dialog that shows
the token also gives ready-to-copy setup for Claude Code and Codex, plus a
prompt any other agent can follow. For Claude Code it is:

```bash
claude mcp add --transport http beepub https://<your-host>/mcp \
  --header "Authorization: Bearer bpk_…"
```

Everything is read-only, scoped to the token's account and its library
access. Chapter summaries are spoiler-protected on the server: the
assistant only sees summaries up to your reading position unless you
explicitly ask for the whole book.

### Reverse proxy

Behind Traefik, Caddy, nginx or another reverse proxy, keep `BACKEND_URL`
pointed at the internal Docker service and set SvelteKit's public origin for
the frontend:

```yaml
services:
  frontend:
    environment:
      ORIGIN: https://reader.example.com
      BACKEND_URL: http://backend:8000
```

`BACKEND_URL` is used only by the frontend server for internal API calls.
Browser requests still go through the public origin and nginx's `/api`
proxy.

### Configuration

The main deployment settings live in `.env`:

- `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`: the database is not
  reachable from outside the compose network, so the defaults are safe to
  keep
- `SECRET_KEY`: JWT signing secret; generated and kept in the `data` volume
  when unset. Set it to control or rotate it; changing it signs everyone
  out
- `PORT`: public nginx port
- `CORS_ORIGINS`: comma-separated public origins allowed to call the API;
  localhost origins on any port are always allowed
- `LOG_FORMAT`: `console` or `json`

API keys for AI and metadata providers are set in the admin settings after
setup.

## Data and backups

Docker Compose keeps runtime data in three named volumes:

- `data`: everything BeePub stores: `books/` (uploads), `covers/`,
  `illustrations/` (generated), and `app/` (the generated JWT secret)
- `postgres_data`: the database
- `redis_data`: Redis state (disposable)

### Backing up

A backup is a dump of the database plus a copy of `data`. Both can be taken
while BeePub is running.

```bash
# The database, as one consistent snapshot
docker compose exec -T postgres pg_dump -U beepub -Fc beepub > beepub-db.dump

# Books, covers, illustrations and the secret
docker compose exec -T backend tar -C /data -cf - . > beepub-data.tar
```

(`beepub` is the default database name and user; use your own if you set
`POSTGRES_DB` / `POSTGRES_USER`. With `BEEPUB_DATA_PATH` set you can copy
that directory instead of the second command.)

Do not back up the database by copying the `postgres_data` volume, or the
`BEEPUB_POSTGRES_PATH` directory, while PostgreSQL is running: files copied
at different moments do not add up to a database that starts. Use
`pg_dump` as above, or stop the stack first.

### Restoring

Onto a fresh install (or an existing one, whose contents are replaced):

```bash
docker compose up -d postgres
docker compose exec -T postgres pg_restore -U beepub -d beepub \
    --clean --if-exists --no-owner < beepub-db.dump
docker compose run --rm -T --no-deps backend tar -C /data -xf - < beepub-data.tar
docker compose up -d
```

Restore both from the same backup: the database says which files exist.

### Upgrading

Each start runs the migrations for the version being started. They only go
forward: an older version cannot run on a database a newer one has
migrated. So:

- Back up before upgrading.
- Set `BEEPUB_VERSION` to a release in `.env` rather than leaving it at
  `latest`, so an upgrade happens when you choose and not whenever the
  images are pulled again.
- To go back to an older version, restore the backup taken before the
  upgrade and start that version.

To keep the data in directories of your own instead (a NAS share, say),
set absolute host paths in `.env`:

```bash
BEEPUB_DATA_PATH=/srv/beepub/data
BEEPUB_POSTGRES_PATH=/srv/beepub/postgres
```

Upgrading from 0.13 or earlier: those versions kept books, covers,
illustrations and the secret in four separate volumes (`books_data`,
`covers_data`, `illustrations_data`, `app_data`). The `migrate` service
moves their files into `data` on the first start, file by file; an
interrupted move resumes on the next start, and it never needs twice the
space. Once it has run, the old volumes are empty and can be removed. If
you had pointed one of them at a host directory, it is left untouched: move
its contents into the matching subdirectory of `BEEPUB_DATA_PATH` (e.g.
`books/`) yourself.

## Development

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build
```

Backend tests:

```bash
cd backend
uv run pytest
```

Frontend checks:

```bash
cd frontend
pnpm format
pnpm check
```

The repository does not include book files, database contents, user data,
API keys, or generated runtime assets.

## License

BeePub is licensed under the GNU Affero General Public License v3.0 or
later. See [LICENSE](LICENSE).

The backend includes vendored EbookLib-derived code, licensed under
AGPLv3-or-later. The frontend vendors foliate-js, which is MIT licensed
(`frontend/src/lib/reader/vendor/foliate/LICENSE`).

The books in the demo and in these screenshots are in the public domain:
English titles from [Standard Ebooks](https://standardebooks.org), Chinese
titles from [Project Gutenberg](https://www.gutenberg.org) and 好讀.
