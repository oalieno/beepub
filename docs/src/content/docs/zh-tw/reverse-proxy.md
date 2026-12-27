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

## 連線至內部網路

伺服器會從其他網站取得 OPDS 目錄、封面與書籍資料，且只連線至公開位址，避免這些網站將伺服器引導至您內部網路上的裝置。允許連線的內部網路主機統一列在**管理 → 設定 → 內部網路**，每個項目可以是：

- 主機名稱，例如 `nas.lan`：該名稱可以位於內部網路。名稱必須完全相同，`nas` 與 `nas.lan` 是兩個項目。
- IP 位址，例如 `192.168.1.10`，或網段，例如 `192.168.1.0/24`：可透過任何名稱連線。

這份清單適用於所有目錄、封面與資料來源，因此公開的目錄也可能將伺服器引導至清單上的主機；目錄儲存的帳號仍只會傳送給該目錄。封面與書籍資料透過 `https://` 取得，清單上的主機則也可以使用 `http://`。連結本機（link-local）位址與雲端主機的中繼資料位址，例如 `169.254.169.254`，一律不會連線。

清單下方列出最近 7 天擋下的主機、需要連線的項目，以及允許的按鈕。若資料來源查不到資料，或目錄無法開啟，請先查看此處。

以下網路環境需要加入項目：

- **Tailscale 等 VPN**：加入主機名稱，或 `100.64.0.0/10`。
- **以替代位址回應的透明代理**，例如 Clash 的 fake-ip 模式：所有網站看起來都位於內部網路。請加入其使用的網段，通常是 `198.18.0.0/15`。

### 代理變數

容器環境中的 `HTTP_PROXY`、`HTTPS_PROXY`、`ALL_PROXY` 與 `NO_PROXY` 會生效。經由代理的連線由代理決定目的地，因此不會依清單檢查；如有需要，請在代理端封鎖內部網路位址。`NO_PROXY` 中的主機會直接連線，並照常檢查。請同時為 `backend` 與 `worker` 設定這些變數。

AI 服務同樣不會檢查。其網址由管理員填寫，因此內部網路上的模型不需要加入清單。
