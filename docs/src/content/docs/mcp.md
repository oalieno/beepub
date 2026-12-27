---
title: AI assistants (MCP)
description: Let AI assistants such as Claude Code and Codex search your library, read chapters and get your highlights and notes over MCP.
---

BeePub has a built-in MCP (Model Context Protocol) server that AI assistants can
use to look things up in your library. All of its tools are read-only, and BeePub
needs no AI key for it.

## Connect an assistant

1. Open **Profile → API Tokens**, enter a name and select **Create**.
2. Copy the token. It is shown only once.
3. In the same window, choose your assistant, then copy and apply the setup.

For Claude Code it is this command:

```bash
claude mcp add --transport http beepub https://reader.example.com/mcp \
  --header "Authorization: Bearer bpk_..."
```

This applies only to the project you run it in. With `--scope user` it applies to
all of your projects.

For Codex, add this to `~/.codex/config.toml`:

```toml
[mcp_servers.beepub]
url = "https://reader.example.com/mcp"
http_headers = { Authorization = "Bearer bpk_..." }
```

Other assistants need support for MCP servers over HTTP (streamable HTTP) and a
way to send an `Authorization` header; BeePub has no OAuth sign-in. An assistant
that runs in the cloud connects from its provider's servers, so BeePub has to be
reachable from the internet over HTTPS.

## What an assistant can do

- Search books by title, author, series or tag; the title need not be exact
- List books by reading status, or find similar books
- See a book's details, your progress, its table of contents and chapter
  summaries
- Search for passages in the text of the whole library or of one book
- Read the text of a chapter
- Get your highlights and the notes on them

A token has the access of the account it belongs to: the libraries that account
can see, and its own reading progress and highlights. It cannot be used to sign in
to the web interface or OPDS. When you no longer need a token, revoke it under
**Profile → API Tokens**. It stops working at once.

When you change your password, BeePub offers to revoke your tokens as well. When
an admin resets it, all of them are revoked. An assistant then needs a new token.

The text, highlights and notes an assistant reads are sent to the company that
provides it, under that company's terms.

## Chapter summaries

Chapter summaries are written by BeePub's own AI features, which need **Tag AI**
set up under **Admin → Settings**. When an assistant looks at a book and chapters
you have read have no summary yet, BeePub creates them in the background with
that AI provider.

To avoid spoilers, summaries stop before the chapter you are in, and there are
none for a book you have not started. BeePub tells assistants to ask for the
summaries of the whole book only when you clearly want them.

This applies to summaries only. Reading a chapter and searching the text are not
limited by your progress and can show parts you have not reached.

## Searching the text

By default the search finds passages that contain the same words. In a large
library, searching every book may time out; name one book instead.

If you set up **Embedding AI** under **Admin → Settings** and run **Embedding**
under **Admin → Jobs**, assistants can also find passages by meaning.
