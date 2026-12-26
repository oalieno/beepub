---
title: Reverse proxy and settings
description: Give BeePub a domain and HTTPS with Caddy or nginx, and what each environment setting does.
---

## Reverse proxy

A reverse proxy handles the domain and HTTPS and passes requests on to BeePub's
port. The web interface, OPDS, KOReader sync and MCP share one address, so there
is nothing to set up for each.

BeePub needs a domain or subdomain of its own, such as `reader.example.com`. It
cannot be served under a path such as `example.com/beepub`.

In these examples BeePub runs on `192.168.1.10`, on port `8080`.

### Caddy

```txt
reader.example.com {
    reverse_proxy 192.168.1.10:8080
}
```

### nginx

```nginx
server {
    listen 443 ssl;
    server_name reader.example.com;

    ssl_certificate     /etc/ssl/reader.example.com.crt;
    ssl_certificate_key /etc/ssl/reader.example.com.key;

    client_max_body_size 510m;

    location / {
        proxy_pass http://192.168.1.10:8080;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 300s;
        proxy_buffering off;
    }
}
```

### Other proxies

With Traefik or another reverse proxy, check these:

- **Headers**: pass on `Host`, `X-Forwarded-Proto` and `X-Forwarded-For`. The last
  two tell BeePub whether the connection is HTTPS and where a sign-in comes from.
- **Upload size**: allow 510 MB. The largest file BeePub accepts is 500 MB, and the
  request that carries it is slightly larger.
- **Timeout**: at least 300 seconds. Books are converted while they are uploaded,
  and large files take longer.
- **Buffering**: do not buffer responses, or answers from AI features appear
  late.

### Set the public address

Set the public address in `docker-compose.override.yml`:

```yaml
services:
  frontend:
    environment:
      ORIGIN: https://reader.example.com
```

Run `docker compose up -d` to apply it.

## Settings

Settings go in `.env`. Run `docker compose up -d` after a change. For the example
file, and for the port, the version and where data is kept, see
[Install](/install/#change-the-settings). Other settings:

- `SESSION_IDLE_DAYS`: how many days without use before you have to sign in again.
  The default is 30.
- `SECRET_KEY`: the key that signs logins. If you do not set one, it is generated
  and stored. Changing it signs everyone out.
- `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`: the name, user and password
  of the database. It cannot be reached from outside, so the defaults are fine.
- `CORS_ORIGINS`: other websites allowed to call BeePub's API from a browser,
  separated by commas. BeePub's own pages and app do not need it.
- `LOG_FORMAT`: the format of the logs, `console` or `json`.

Decide on the three database settings before the first start. PostgreSQL applies
them only when it creates the database, and if you change them later BeePub can no
longer connect to it. Use only letters and digits in the password.

If a setting has no effect, your `docker-compose.yml` may be from an older
version. [Download it again](/backup/#update-docker-composeyml).

Keys for AI providers are entered under **Admin → Settings**, and keys for book
data sources under **Admin → Metadata sources**.
