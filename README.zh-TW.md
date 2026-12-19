<p align="center">
  <img src="frontend/static/logo.png" alt="" width="120">
</p>

<h1 align="center">BeePub</h1>

<p align="center">
  電子書管理與閱讀平台，可架設在自己的伺服器或 NAS 上
</p>

<p align="center">
  <a href="https://github.com/oalieno/beepub/releases"><img src="https://img.shields.io/github/v/release/oalieno/beepub?color=c8963e" alt="最新版本"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/oalieno/beepub?color=6b5a3e" alt="授權：AGPL-3.0"></a>
  <a href="https://demo.beepub.app"><img src="https://img.shields.io/badge/demo-demo.beepub.app-2f6f5e" alt="線上試用"></a>
</p>

<p align="center">
  <a href="https://beepub.app/zh-tw/">官方網站</a> ·
  <a href="https://demo.beepub.app">線上試用</a> ·
  <a href="#快速安裝">快速安裝</a> ·
  <a href="#功能">功能</a> ·
  <a href="README.md">English</a>
</p>

<p align="center">
  <img src="docs/src/assets/screenshots/hero.zh-TW.webp" alt="BeePub：電腦上的書庫、直排中文書的閱讀畫面，以及手機上有劃線的英文書">
</p>

BeePub 是自架的電子書庫，書籍存放在自己的伺服器，可在瀏覽器、iPhone 與 iPad 上閱讀，也能透過 OPDS 與 KOReader 搭配電子閱讀器使用。它可以取代 calibre-web，且不需要先安裝 Calibre。

## 功能

### 中文支援度高

- 支援直排，標點位置正確
- 每本書可個別切換橫排或直排
- 繁簡通用搜尋，輸入繁體也能找到簡體書
- 簡體書可轉換為繁體，並保留劃線
- TXT 小說自動分章，支援 UTF-8、GBK、Big5 編碼
- 書籍資料來源包含博客來、金石堂、Readmoo、Pubu，以及 Google Books、Open Library、Goodreads、Hardcover
- 介面語言：繁體中文、简体中文、English

### 自動轉檔

支援上傳 **EPUB、MOBI、AZW3、TXT、CBZ**，並自動轉換為 EPUB。Kindle 格式的書同樣能使用劃線、搜尋、離線閱讀與 KOReader 同步，原始檔案會保留。

### 大型書庫也能快速瀏覽

已在超過 50,000 本書的書庫上實測。採用 PostgreSQL，並針對瀏覽與搜尋最佳化索引與查詢：伺服器回應一頁書庫約 20 毫秒，多數搜尋在 50 毫秒內完成。

### 跨裝置閱讀與整合

- **iOS app（即將推出）**：支援 iPhone 與 iPad，可下載書籍離線閱讀，也可不連接伺服器單獨使用
- **KOReader**：內建進度同步伺服器，無須另外架設
- **OPDS**：支援 OPDS 的閱讀 app 皆可瀏覽與下載書籍，也能在 BeePub 中加入其他 OPDS 書目
- **Calibre**：可直接連結現有書庫，僅讀取，不會修改書籍檔案與 `metadata.db`

### AI（選配）

不啟用 AI 也能使用完整的書庫與閱讀功能。MCP 不需要 API 金鑰，其他功能可使用 Gemini 或相容 OpenAI 的 API。

- 透過 [MCP](#ai-助理mcp) 讓 Claude 等 AI 助理存取書庫，章節摘要預設只提供到目前的閱讀進度
- 伴讀助理，可針對正在閱讀的內容提問
- 自動標籤、章節摘要、插圖生成
- 語意搜尋與相似書籍推薦

### 閱讀與書庫管理

- **閱讀**：翻頁與連續捲動、仿真翻頁、劃線與筆記、自選字型、深色模式、連續閱讀天數
- **管理**：多書庫與使用者權限、書架、系列、標籤、批次編輯、重複書籍偵測、實體書登錄
- **版本**：同一作品的不同版本合併顯示，各自保留閱讀進度

## 線上試用

**[demo.beepub.app](https://demo.beepub.app)**：在登入頁一鍵登入（`demo` / `demodemo`）。書庫收錄約四十本中英文公版書，部分為直排。每
6 小時重置一次。

## 截圖

<table>
  <tr>
    <td width="50%"><img src="docs/src/assets/screenshots/vertical.webp" alt="直排中文書與劃線"></td>
    <td width="50%"><img src="docs/src/assets/screenshots/english.webp" alt="英文書與劃線"></td>
  </tr>
  <tr>
    <td><img src="docs/src/assets/screenshots/library.zh-TW.webp" alt="封面檢視的書庫"></td>
    <td><img src="docs/src/assets/screenshots/dark.webp" alt="深色模式的閱讀器"></td>
  </tr>
  <tr>
    <td><img src="docs/src/assets/screenshots/discover.zh-TW.webp" alt="探索頁的推薦"></td>
    <td><img src="docs/src/assets/screenshots/highlights.zh-TW.webp" alt="所有劃線和筆記集中在一頁"></td>
  </tr>
</table>

<p align="center">
  <img src="docs/src/assets/screenshots/phones.zh-TW.webp" alt="手機上的首頁、直排書與書籍頁面" width="85%">
</p>

## 快速安裝

只需要一個 compose 檔，無須額外設定。所有服務皆使用 GHCR 上預先建置的映像（amd64 / arm64）。

```bash
mkdir beepub && cd beepub
curl -LO https://raw.githubusercontent.com/oalieno/beepub/main/docker-compose.yml
docker compose up -d
```

開啟 `http://localhost` 註冊，第一個帳號即為管理員。JWT 密鑰會在第一次啟動時自動產生，存在 `data`
volume 裡；資料庫僅能從 compose 網路內部連線。

使用 Portainer、Synology Container Manager 或其他 compose 介面時，可直接將 `docker-compose.yml`
貼成 stack，它不依賴其他檔案。

要改連接埠、密鑰或指定版本，把範例設定檔下載到 compose 檔旁邊，取消註解需要的項目：

```bash
curl -Lo .env https://raw.githubusercontent.com/oalieno/beepub/main/.env.example
```

若要固定版本而不使用 `latest`，請在 `.env` 設定 `BEEPUB_VERSION=0.18.0`。升級方式：

```bash
docker compose pull && docker compose up -d
```

資料庫升級會在啟動時自動執行，且無法降版，升級前請[先備份](#資料與備份)。

### 從原始碼建置

每個服務都附了 build context，同一份 compose 檔就能在本機建映像：

```bash
git clone https://github.com/oalieno/beepub.git && cd beepub
docker compose up -d --build
```

## 設定指南

### 匯入 Calibre 書庫

把 Calibre 書庫（包含 `metadata.db` 的資料夾）以唯讀方式掛載到 `backend` 和 `worker`；`docker-compose.yml`
中兩個服務都已附上註解掉的設定：

```yaml
volumes:
  # ...existing volumes...
  - /path/to/calibre:/calibre:ro
```

重新啟動後，到 **管理 → Calibre** 匯入偵測到的書庫。書直接從掛載點讀取，BeePub 不會寫入你的
Calibre 書庫；之後在 Calibre 新增或修改的書，會由定期同步自動加入。要提供多個書庫，就把每個書庫掛成
`/calibre` 底下的子資料夾。

### 電子閱讀器：OPDS 與 KOReader 同步

任何 OPDS 用戶端（KOReader、Readest、Foliate、Cantook 和大多數閱讀器 app）都能瀏覽、搜尋、下載你的書：

```
書目網址：  https://<你的網址>/opds
帳號密碼：  你的 BeePub 帳號和密碼（HTTP Basic）
```

KOReader 還能透過 BeePub 同步閱讀進度。在 KOReader 打開 **工具 → 進度同步 → 自訂同步伺服器**，設定：

```
伺服器：  https://<你的網址>/kosync
帳號：    你的 BeePub 帳號
密碼：    你的 BeePub 密碼
```

KOReader 裝置之間會同步到精確位置，與書庫相符的書籍，也會在 BeePub 中顯示閱讀器上的進度。從舊版升級後，請先登入網頁一次，舊帳號才會啟用同步。比對書用的是
KOReader 預設的 _binary_ 檢查碼，所以請透過 OPDS 下載書，兩邊才會是同一個檔案。

### AI 助理：MCP

BeePub 內建 MCP（Model Context Protocol）伺服器，AI 助理可以直接使用*你的*書庫：以模糊書名、關鍵字或標籤找書、搜尋全文段落、讀取章節、回顧目前進度之前的內容，以及取得劃線與筆記。

在 **個人 → API Token** 建立 token。顯示 token 的視窗裡有 Claude Code 和 Codex 可以直接複製的設定，也提供適用於其他助理的設定提示。Claude
Code 的設定是：

```bash
claude mcp add --transport http beepub https://<你的網址>/mcp \
  --header "Authorization: Bearer bpk_…"
```

所有工具皆為唯讀，範圍限於 token 所屬帳號能看到的書庫。章節摘要的防劇透在伺服器端執行：除非你明確要求整本書，助理只能取得目前閱讀進度之前的摘要。

### 反向代理

放在 Traefik、Caddy、nginx 等反向代理後面時，`BACKEND_URL` 維持指向內部的 Docker 服務，並替前端設定
SvelteKit 的公開網址：

```yaml
services:
  frontend:
    environment:
      ORIGIN: https://reader.example.com
      BACKEND_URL: http://backend:8000
```

`BACKEND_URL` 只給前端伺服器呼叫內部 API 用，瀏覽器的請求仍然走公開網址和 nginx 的 `/api` 代理。

### 設定

主要設定都在 `.env`：

- `POSTGRES_DB`、`POSTGRES_USER`、`POSTGRES_PASSWORD`：資料庫無法從 compose 網路外連線，可安全使用預設值
- `SECRET_KEY`：JWT 簽章密鑰；沒設定時會自動產生並存在 `data` volume。要自己控管或更換時再設定，更換後所有人都會被登出
- `PORT`：對外的 nginx 連接埠
- `CORS_ORIGINS`：允許呼叫 API 的公開網址，以逗號分隔；任何連接埠的 localhost 一律允許
- `LOG_FORMAT`：`console` 或 `json`

AI 與書籍資料來源的 API 金鑰，安裝完成後在管理設定頁填寫。

## 資料與備份

Docker Compose 把執行資料放在三個 named volume：

- `data`：BeePub 儲存的所有檔案：`books/`（上傳的書）、`covers/`、`illustrations/`（產生的插圖）、`app/`（自動產生的
  JWT 密鑰）
- `postgres_data`：資料庫
- `redis_data`：Redis 狀態（可丟棄）

### 備份

完整備份包含兩部分：資料庫 dump 與 `data` 的副本。兩者都可以在 BeePub 執行中進行。

```bash
# 資料庫，一致的快照
docker compose exec -T postgres pg_dump -U beepub -Fc beepub > beepub-db.dump

# 書、封面、插圖和密鑰
docker compose exec -T backend tar -C /data -cf - . > beepub-data.tar
```

（`beepub` 是預設的資料庫名稱和使用者；如果設過 `POSTGRES_DB` / `POSTGRES_USER`，
請改用對應的值。若設定了 `BEEPUB_DATA_PATH`，第二行可改為直接複製該資料夾。）

PostgreSQL 執行中時，不要直接複製 `postgres_data` volume 或 `BEEPUB_POSTGRES_PATH`
資料夾來備份：不同時間點複製的檔案無法還原成可啟動的資料庫。請用上面的 `pg_dump`，或先停掉整個 stack。

### 還原

還原到全新安裝（或覆蓋既有安裝的內容）：

```bash
docker compose up -d postgres
docker compose exec -T postgres pg_restore -U beepub -d beepub \
    --clean --if-exists --no-owner < beepub-db.dump
docker compose run --rm -T --no-deps backend tar -C /data -xf - < beepub-data.tar
docker compose up -d
```

兩者必須來自同一次備份，因為資料庫記錄了應有的檔案。

### 升級

每次啟動都會執行該版本的資料庫升級，且無法降版：由新版升級過的資料庫無法再用於舊版。因此：

- 升級前先備份。
- 在 `.env` 把 `BEEPUB_VERSION` 設為固定版本，避免使用 `latest` 時因重新拉取映像而意外升級。
- 若要退回舊版，請先還原升級前的備份，再啟動舊版。

若要將資料存放在指定的資料夾（例如 NAS 的共享資料夾），請在 `.env` 設定主機上的絕對路徑：

```bash
BEEPUB_DATA_PATH=/srv/beepub/data
BEEPUB_POSTGRES_PATH=/srv/beepub/postgres
```

從 0.13 或更早的版本升級：那些版本把書、封面、插圖和密鑰分放在四個 volume（`books_data`、`covers_data`、`illustrations_data`、`app_data`）。`migrate`
服務第一次啟動時會逐檔搬進 `data`；若中斷，下次啟動會繼續，也不需要兩倍空間。搬完後舊 volume
就空了，可以刪除。如果你曾把其中某個指到主機資料夾，該資料夾不會變動，請自行將內容搬到 `BEEPUB_DATA_PATH`
底下對應的子資料夾（例如 `books/`）。

## 開發

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build
```

後端測試：

```bash
cd backend
uv run pytest
```

前端檢查：

```bash
cd frontend
pnpm format
pnpm check
```

本 repo 不包含書籍檔案、資料庫內容、使用者資料、API 金鑰或執行時產生的檔案。

## 授權

BeePub 採用 GNU Affero General Public License v3.0 或更新版本授權，見 [LICENSE](LICENSE)。

後端內含衍生自 EbookLib 的程式碼，以 AGPLv3 或更新版本授權。前端內含 foliate-js，以 MIT 授權（`frontend/src/lib/reader/vendor/foliate/LICENSE`）。

Demo 網站和截圖裡的書都是公版書：英文書來自 [Standard Ebooks](https://standardebooks.org)，中文書來自
[Project Gutenberg](https://www.gutenberg.org) 和好讀。
