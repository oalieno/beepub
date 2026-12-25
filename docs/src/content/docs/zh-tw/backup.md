---
title: 備份、還原與升級
description: 備份 BeePub 的資料庫與檔案、還原至原本或新的伺服器、升級或退回舊版本，以及將資料存放在指定的資料夾。
---

以下指令皆在 `docker-compose.yml` 所在的資料夾執行。

## 備份

備份包含資料庫的匯出檔與儲存檔案的副本，兩者都能在 BeePub 執行時進行：

```bash
docker compose exec -T postgres pg_dump -U beepub -Fc beepub > beepub-db.dump
docker compose exec -T backend tar -C /data -cf - . > beepub-data.tar
```

請將兩個檔案一起保存，並一併保存 `.env` 與 `docker-compose.override.yml`（如有）。備份中包含密碼的雜湊值、API 金鑰與 OPDS 目錄的密碼，請妥善保管。

- 若設定了 `POSTGRES_USER` 或 `POSTGRES_DB`，請將第一個指令中的 `-U beepub` 與最後的 `beepub` 改為對應的值。
- 若設定了 `BEEPUB_DATA_PATH`，可直接複製該資料夾，取代第二個指令。
- 請勿在 PostgreSQL 執行時直接複製資料庫的 volume 或 `BEEPUB_POSTGRES_PATH` 資料夾，這樣的副本可能無法使用。
- 以**同步**方式連結的 [Calibre 書庫](/zh-tw/calibre/)，書籍檔案不在備份中，請另外備份。

## 還原

還原會取代目前資料庫的所有內容。BeePub 的版本必須與備份時相同，或比備份時更新。

若要還原至新的伺服器，請先依[安裝](/zh-tw/install/)下載 `docker-compose.yml`，並放回 `.env` 與 `docker-compose.override.yml`。不需要先啟動 BeePub 或註冊帳號。

將兩個備份檔放在同一個資料夾，然後執行：

```bash
docker compose down
docker compose up -d --wait postgres
docker compose exec -T postgres pg_restore -U beepub -d postgres \
  --create --clean --if-exists --no-owner --exit-on-error < beepub-db.dump
docker compose run --rm -T --no-deps backend tar -C /data -xf - < beepub-data.tar
docker compose up -d
```

第三個指令會刪除並重新建立資料庫。若設定了 `POSTGRES_USER`，請將 `-U beepub` 改為對應的值；`-d postgres` 不需要修改。

兩個檔案必須來自同一次備份，因為資料庫記錄了應有的檔案。

## 升級

升級前請先[備份](#備份)。新版本啟動時會自動升級資料庫，升級後的資料庫無法再以舊版本執行。

1. 在 [Releases](https://github.com/oalieno/beepub/releases) 閱讀目前版本之後每個版本的 Upgrade notes。
2. 若設定了 `BEEPUB_VERSION`，請在 `.env` 改為新的版本號。
3. 下載新版本並重新啟動：

```bash
docker compose pull && docker compose up -d
```

建議以 `BEEPUB_VERSION` 指定版本。未指定時使用 `latest`，重新下載映像時就會升級。

### 更新 docker-compose.yml

部分版本需要新的 `docker-compose.yml`，Upgrade notes 會註明。請在執行上述指令前重新下載：

```bash
curl -LO https://raw.githubusercontent.com/oalieno/beepub/main/docker-compose.yml
```

自己的修改，例如 Calibre 的掛載，請寫在 `docker-compose.override.yml`，重新下載時才不會遺失。

### 退回舊版本

在 `.env` 將 `BEEPUB_VERSION` 改為原本的版本號，再依[還原](#還原)的步驟還原升級前的備份。備份之後的變更不會保留。

### 從 0.13 或更早的版本升級

這些版本將書籍、封面、插圖與密鑰分別存放在四個 volume，自 0.14 起合併為一個。升級時請重新下載 `docker-compose.yml`，第一次啟動時會自動搬移檔案。

- 搬移完成前無法使用 BeePub，書籍較多時需要一段時間。若中斷，下次啟動會繼續。
- 檔案會逐一搬移，不需要兩倍的空間。搬移後舊的 volume 是空的，不需要處理。
- 若曾將其中一個 volume 指向主機上的資料夾，該資料夾不會自動搬移。請自行將內容移至 `BEEPUB_DATA_PATH` 下對應的子資料夾：`books`、`covers`、`illustrations` 或 `app`。

## 資料存放位置

預設使用三個 Docker volume：

- `data`：書籍、封面、插圖，以及自動產生的密鑰
- `postgres_data`：資料庫，包含帳號、書籍資料、閱讀進度、畫線與筆記
- `redis_data`：背景工作的暫存資料，不需要備份

`docker compose down` 會保留這些資料，加上 `-v` 則會全部刪除。

若要存放在指定的資料夾，請在 `.env` 填入主機上的絕對路徑：

```bash
BEEPUB_DATA_PATH=/srv/beepub/data
BEEPUB_POSTGRES_PATH=/srv/beepub/postgres
```

請在第一次啟動前設定。已有資料時，請先[備份](#備份)，設定路徑後再依[還原](#還原)的步驟將資料寫入新的位置。

資料庫的資料夾請使用伺服器本機的磁碟，避免使用透過網路掛載的資料夾。
