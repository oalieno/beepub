---
title: 安裝
description: 使用 Docker Compose 在自己的伺服器上執行 BeePub，並設定網域、備份與更新。
---

BeePub 在自己的電腦、NAS 或伺服器上執行。需要一台 amd64 或 arm64 的機器，並安裝
[Docker](https://docs.docker.com/get-docker/) 與 Docker Compose。

## 啟動 BeePub

```bash
mkdir beepub && cd beepub
curl -LO https://raw.githubusercontent.com/oalieno/beepub/main/docker-compose.yml
docker compose up -d
```

開啟 `http://localhost`，或在 `http://` 後輸入伺服器的位址，然後註冊帳號。**第一個帳號即為管理員。**

之後預設關閉註冊。可在**管理 → 使用者**中為其他人建立帳號，或在**管理 → 設定**中開放註冊。

使用 Portainer、Synology Container Manager 或其他 compose 介面時，可將
[`docker-compose.yml`](https://raw.githubusercontent.com/oalieno/beepub/main/docker-compose.yml)
的內容直接貼為 stack 定義，它不依賴其他檔案。

## 加入書籍

建立書庫後，進入書庫並上傳 EPUB、MOBI、AZW3、TXT 或 CBZ 檔案。

若要使用現有的 Calibre 書庫，請參考[匯入 Calibre 書庫](https://github.com/oalieno/beepub/blob/main/README.zh-TW.md#匯入-calibre-書庫)。BeePub 直接從原位置讀取，不會寫入 Calibre 書庫。

## 變更設定

BeePub 不需要任何設定即可啟動。若要變更連接埠、版本或資料存放位置，請將範例設定檔下載到 `docker-compose.yml` 所在的資料夾，並取消註解需要的項目：

```bash
curl -Lo .env https://raw.githubusercontent.com/oalieno/beepub/main/.env.example
docker compose up -d
```

| 設定                                       | 用途                               |
| ------------------------------------------ | ---------------------------------- |
| `PORT`                                     | BeePub 使用的連接埠，預設為 80。   |
| `BEEPUB_VERSION`                           | 固定使用某個版本，例如 `0.18.0`。  |
| `BEEPUB_DATA_PATH`、`BEEPUB_POSTGRES_PATH` | 將書籍與資料庫存放在指定的資料夾。 |

兩個路徑請在第一次啟動前設定。之後才變更，不會搬移已儲存的資料。

## 使用自己的網域

將 BeePub 放在 Caddy、Traefik 或 nginx 等反向代理後方，由反向代理處理 HTTPS。代理的目標是 BeePub 的連接埠，並在 `docker-compose.override.yml` 中設定對外網址：

```yaml
services:
  frontend:
    environment:
      ORIGIN: https://reader.example.com
```

若 BeePub 可從網際網路連線，請務必使用 HTTPS，否則密碼會在未加密的狀態下傳送。

## 備份

備份包含資料庫的匯出檔與儲存檔案的副本，兩者都能在 BeePub 執行時進行。

```bash
docker compose exec -T postgres pg_dump -U beepub -Fc beepub > beepub-db.dump
docker compose exec -T backend tar -C /data -cf - . > beepub-data.tar
```

請將兩個檔案一起保存。還原方式請參考[還原](https://github.com/oalieno/beepub/blob/main/README.zh-TW.md#還原)。

## 更新

更新前請先備份：資料庫升級後，無法再以舊版本執行。

```bash
docker compose pull && docker compose up -d
```

若設定了 `BEEPUB_VERSION`，請先改為新的版本號再執行。各版本的變更列於 [Releases](https://github.com/oalieno/beepub/releases)；跨版本更新時，請閱讀中間每個版本的 Upgrade notes。

## 其他指南

以下內容目前收錄於 README：

- [電子閱讀器：OPDS 與 KOReader 同步](https://github.com/oalieno/beepub/blob/main/README.zh-TW.md#電子閱讀器opds-與-koreader-同步)
- [AI 助理：MCP](https://github.com/oalieno/beepub/blob/main/README.zh-TW.md#ai-助理mcp)
