<p align="center">
  <img src="frontend/static/logo.png" alt="" width="120">
</p>

<h1 align="center">BeePub</h1>

<p align="center">
  A self-hosted ebook library and reader
</p>

<p align="center">
  <a href="https://github.com/oalieno/beepub/releases"><img src="https://img.shields.io/github/v/release/oalieno/beepub?color=c8963e" alt="Release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/oalieno/beepub?color=6b5a3e" alt="License: AGPL-3.0"></a>
  <a href="https://demo.beepub.app"><img src="https://img.shields.io/badge/demo-demo.beepub.app-2f6f5e" alt="Live demo"></a>
</p>

<p align="center">
  <a href="https://beepub.app">Website</a> ·
  <a href="https://demo.beepub.app">Live demo</a> ·
  <a href="#quick-start">Quick start</a> ·
  <a href="#features">Features</a> ·
  <a href="README.zh-TW.md">繁體中文</a>
</p>

<p align="center">
  <a href="https://apps.apple.com/app/id6761373782"><img src="docs/src/assets/app-store.svg" alt="Download on the App Store" height="44"></a>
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

Upload **EPUB, PDF, MOBI, AZW3, FB2, TXT, CBZ, CBR or CB7**. Everything but
PDF becomes EPUB on the way in, so a Kindle book gets the same highlights,
search, offline reading and KOReader sync as any other. The original file is
kept. A PDF stays as it is and is read page by page, with highlights and
search too, as long as it has text and is not only scanned pictures.

### Fast with large libraries

Tested with a library of over 50,000 books. Built on PostgreSQL, with
indexes and queries tuned for browsing and search: the server answers a
library page in about 20 ms and most searches within 50 ms.

### Devices and integrations

- **[iOS app](https://apps.apple.com/app/id6761373782)** for iPhone and iPad: download books and read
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
  [MCP](https://beepub.app/mcp/); chapter summaries stop where you stopped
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

Open `http://localhost` and register, before BeePub can be reached from the
internet: the first account becomes the admin. A JWT secret is generated on
first start and kept in the `data` volume, and the database is only reachable
inside the compose network.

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
[take a backup first](https://beepub.app/backup/).

### Building from source

Every service also has a build context, so the same compose file builds
the images locally:

```bash
git clone https://github.com/oalieno/beepub.git && cd beepub
docker compose up -d --build
```

## Guides

- [Calibre](https://beepub.app/calibre/): use an existing Calibre library,
  read in place
- [E-readers and OPDS](https://beepub.app/e-readers/): browse and download from
  KOReader and other apps, and sync reading progress
- [AI assistants (MCP)](https://beepub.app/mcp/): let an assistant search and
  read your library
- [Reverse proxy and settings](https://beepub.app/reverse-proxy/): your own
  domain, HTTPS, and every setting
- [Backup, restore and upgrade](https://beepub.app/backup/), and where the data
  is kept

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
