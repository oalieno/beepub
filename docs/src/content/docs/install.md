---
title: Install
description: Run BeePub on your own server with Docker Compose, open it to your devices, and keep it up to date.
---

BeePub runs on your own computer, NAS or server. You need
[Docker](https://docs.docker.com/get-docker/) with Docker Compose, on an amd64
or arm64 machine.

## Start BeePub

```bash
mkdir beepub && cd beepub
curl -LO https://raw.githubusercontent.com/oalieno/beepub/main/docker-compose.yml
docker compose up -d
```

Open `http://localhost`, or `http://` and the address of the server, and create
an account. **The first account becomes the admin.**

Do this before BeePub can be reached from the internet. As long as it has no
account, anyone who can open the page can create the first one.

After that, registration is closed. Add other people under **Admin → Users**, or
let them register by turning registration on under **Admin → Settings**.

In Portainer, Synology Container Manager or another compose interface, paste
the contents of
[`docker-compose.yml`](https://raw.githubusercontent.com/oalieno/beepub/main/docker-compose.yml)
as the stack definition. It refers to no other files.

## Add books

Create a library, open it, and upload EPUB, PDF, MOBI, AZW3, FB2, TXT, CBZ, CBR
or CB7 files.

To use an existing Calibre library, see [Calibre](/calibre/). BeePub reads it in
place and never writes to it.

## Choose who sees a library

Every account can see every library, unless an admin turns a library off for it
under **Admin → Users**.

To keep a library to yourself or to a few people, turn off **New accounts can see
this library** when you create it. Only admins see it then. Open it to the people
it is for on their pages under **Admin → Users**.

You can also change this later, with **Edit library** in the library's menu. It
then applies to accounts created from that point on: what existing accounts can
see stays as it is.

## Change the settings

BeePub starts without any configuration. To change the port, the version or
where the data is kept, download the example file next to `docker-compose.yml`
and uncomment what you need:

```bash
curl -Lo .env https://raw.githubusercontent.com/oalieno/beepub/main/.env.example
docker compose up -d
```

| Setting                                    | What it does                                               |
| ------------------------------------------ | ---------------------------------------------------------- |
| `PORT`                                     | The port BeePub is opened on. The default is 80.           |
| `BEEPUB_VERSION`                           | Stays on one release, for example `0.18.0`.                |
| `BEEPUB_DATA_PATH`, `BEEPUB_POSTGRES_PATH` | Keep the books and the database in folders of your choice. |

Set the two paths before the first start. Changing them later does not move
data that is already stored.

The other settings are described under [Settings](/reverse-proxy/#settings).

## Use your own domain

Put BeePub behind a reverse proxy such as Caddy, Traefik or nginx, and let the
proxy handle HTTPS. Point it at BeePub's port, and give the frontend its public
address in a `docker-compose.override.yml`:

```yaml
services:
  frontend:
    environment:
      ORIGIN: https://reader.example.com
```

Use HTTPS if BeePub can be reached from the internet: without it, passwords
travel unprotected. For sample configurations, see
[Reverse proxy](/reverse-proxy/).

## Back up

A backup is a dump of the database and a copy of the stored files. Both can be
taken while BeePub is running.

```bash
docker compose exec -T postgres pg_dump -U beepub -Fc beepub > beepub-db.dump
docker compose exec -T backend tar -C /data -cf - . > beepub-data.tar
```

Keep the two files together. To restore them, see [Restore](/backup/#restore).

## Update

Back up first: an older version cannot run on a database a newer one has
updated.

```bash
docker compose pull && docker compose up -d
```

If you set `BEEPUB_VERSION`, change it to the new release before running this.
What changed is listed under
[Releases](https://github.com/oalieno/beepub/releases); read the upgrade notes
of every version you skip. To go back a version, or to upgrade from 0.13 or
earlier, see [Upgrade](/backup/#upgrade).

## More guides

- [E-readers and OPDS](/e-readers/)
- [AI assistants (MCP)](/mcp/)
