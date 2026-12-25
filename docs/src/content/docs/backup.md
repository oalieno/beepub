---
title: Backup, restore and upgrade
description: Back up BeePub's database and files, restore them on the same or a new server, upgrade or go back a version, and keep the data in folders of your choice.
---

Run the commands on this page in the folder with `docker-compose.yml`.

## Back up

A backup is a dump of the database and a copy of the stored files. Both can be
taken while BeePub is running:

```bash
docker compose exec -T postgres pg_dump -U beepub -Fc beepub > beepub-db.dump
docker compose exec -T backend tar -C /data -cf - . > beepub-data.tar
```

Keep the two files together, along with `.env` and `docker-compose.override.yml`
if you have them. A backup contains password hashes, API keys and the passwords of
OPDS catalogs, so store it where others cannot read it.

- If you set `POSTGRES_USER` or `POSTGRES_DB`, use your own values for
  `-U beepub` and the last `beepub` in the first command.
- If you set `BEEPUB_DATA_PATH`, you can copy that folder instead of running the
  second command.
- Do not copy the database's volume or the `BEEPUB_POSTGRES_PATH` folder while
  PostgreSQL is running. Such a copy may not be usable.
- The book files of a [Calibre library](/calibre/) linked with **Sync** are not in
  the backup. Back them up separately.

## Restore

Restoring replaces everything in the current database. The version of BeePub has
to be the one the backup was made with, or a newer one.

To restore on a new server, first download `docker-compose.yml` as described in
[Install](/install/), and put `.env` and `docker-compose.override.yml` back next
to it. You do not need to start BeePub or create an account first.

Put both backup files in the same folder and run:

```bash
docker compose down
docker compose up -d --wait postgres
docker compose exec -T postgres pg_restore -U beepub -d postgres \
  --create --clean --if-exists --no-owner --exit-on-error < beepub-db.dump
docker compose run --rm -T --no-deps backend tar -C /data -xf - < beepub-data.tar
docker compose up -d
```

The third command deletes the database and creates it again. If you set
`POSTGRES_USER`, use your own value for `-U beepub`; leave `-d postgres` as it is.

Both files must come from the same backup, because the database records which files
should exist.

## Upgrade

[Back up](#back-up) first. A new version updates the database when it starts, and
an older version cannot run on the updated database.

1. Under [Releases](https://github.com/oalieno/beepub/releases), read the upgrade
   notes of every version after yours.
2. If you set `BEEPUB_VERSION`, change it to the new version in `.env`.
3. Download the new version and restart:

```bash
docker compose pull && docker compose up -d
```

Set `BEEPUB_VERSION` so that upgrades happen when you choose. Without it BeePub
follows `latest`, and is upgraded whenever the images are downloaded again.

### Update docker-compose.yml

Some versions need a new `docker-compose.yml`; their upgrade notes say so. Download
it again before running the command above:

```bash
curl -LO https://raw.githubusercontent.com/oalieno/beepub/main/docker-compose.yml
```

Put your own changes, such as the mount for a Calibre library, in
`docker-compose.override.yml`, so that they are not lost when you do.

### Go back to an older version

Change `BEEPUB_VERSION` in `.env` back to the older version, then follow
[Restore](#restore) with the backup you made before the upgrade. Anything changed
since that backup is lost.

### Upgrade from 0.13 or earlier

These versions kept books, covers, illustrations and the secret key in four
separate volumes. Since 0.14 there is one. Download `docker-compose.yml` again when
you upgrade, and the first start moves the files for you.

- BeePub cannot be used until the move is done, which takes a while with many
  books. If it is interrupted, it continues at the next start.
- Files are moved one at a time, so the move does not need twice the space. The old
  volumes are empty afterwards and need no attention.
- If you had pointed one of the volumes at a folder on the host, that folder is not
  moved. Move its contents yourself into the matching subfolder of
  `BEEPUB_DATA_PATH`: `books`, `covers`, `illustrations` or `app`.

## Where the data is kept

By default BeePub uses three Docker volumes:

- `data`: books, covers, illustrations and the generated secret key
- `postgres_data`: the database, with accounts, book details, reading progress,
  highlights and notes
- `redis_data`: temporary data for background jobs, which needs no backup

`docker compose down` keeps them. With `-v` it deletes all of them.

To keep the data in folders of your choice, set absolute paths on the host in
`.env`:

```bash
BEEPUB_DATA_PATH=/srv/beepub/data
BEEPUB_POSTGRES_PATH=/srv/beepub/postgres
```

Set them before the first start. If you already have data, [back up](#back-up),
set the paths, and then follow [Restore](#restore) to put the data in the new
place.

Keep the database folder on a disk of the server itself, not in a folder mounted
over the network.
