---
title: 反向代理與設定
description: 以 Caddy 或 nginx 為 BeePub 設定網域與 HTTPS，以及各項環境設定的用途。
---

## 反向代理

反向代理負責網域與 HTTPS，並將請求轉送至 BeePub 的連接埠。網頁、OPDS、KOReader 同步與 MCP 使用同一個網址，不需要分別設定。

BeePub 必須使用獨立的網域或子網域，例如 `reader.example.com`，不支援 `example.com/beepub` 這類子路徑。

以下範例中，BeePub 位於 `192.168.1.10`，連接埠為 `8080`。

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

### 其他反向代理

使用 Traefik 或其他反向代理時，請確認下列項目：

- **標頭**：轉送 `Host`、`X-Forwarded-Proto` 與 `X-Forwarded-For`。BeePub 依後兩者判斷連線是否為 HTTPS，以及登入請求的來源。
- **上傳大小**：允許 510 MB。BeePub 單一檔案的上限為 500 MB，上傳請求會比檔案稍大。
- **逾時**：不少於 300 秒。上傳時會同時轉檔，較大的檔案需要較長的時間。
- **緩衝**：不緩衝回應，否則 AI 的回答會延遲顯示。

### 設定對外網址

在 `docker-compose.override.yml` 中設定對外網址：

```yaml
services:
  frontend:
    environment:
      ORIGIN: https://reader.example.com
```

執行 `docker compose up -d` 套用設定。

## 設定

設定寫在 `.env`，變更後執行 `docker compose up -d` 套用。範例檔的下載方式，以及連接埠、版本與資料存放位置的設定，請參考[安裝](/zh-tw/install/#變更設定)。其他設定如下：

- `SESSION_IDLE_DAYS`：登入後未使用多少天需要重新登入，預設為 30。
- `SECRET_KEY`：用於簽署登入狀態的密鑰，未設定時會自動產生並儲存。變更後，所有使用者都需要重新登入。
- `POSTGRES_DB`、`POSTGRES_USER`、`POSTGRES_PASSWORD`：資料庫的名稱、使用者與密碼。資料庫無法從外部連線，可使用預設值。
- `CORS_ORIGINS`：允許在瀏覽器中呼叫 BeePub API 的其他網站，以逗號分隔。BeePub 的網頁與 app 不需要此設定。
- `LOG_FORMAT`：紀錄檔的格式，`console` 或 `json`。

資料庫的三項設定請在第一次啟動前決定。PostgreSQL 只在建立資料庫時套用這些值，之後變更會使 BeePub 無法連線至資料庫。密碼請只使用英文字母與數字。

若設定沒有作用，`docker-compose.yml` 可能是較舊的版本，請[重新下載](/zh-tw/backup/#更新-docker-composeyml)。

AI 服務的金鑰在**管理 → 設定**中填寫，書籍資料來源的金鑰在**管理 → 中繼資料來源**中填寫。
