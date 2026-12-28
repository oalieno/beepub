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
  <a href="https://apps.apple.com/app/id6761373782"><img src="docs/src/assets/app-store.zh-TW.svg" alt="在 App Store 下載" height="44"></a>
</p>

<p align="center">
  <img src="docs/src/assets/screenshots/hero.zh-TW.webp" alt="BeePub：電腦上的書庫、直排中文書的閱讀畫面，以及手機上有畫線的英文書">
</p>

BeePub 是自架的電子書庫，書籍存放在自己的伺服器，可在瀏覽器、iPhone 與 iPad 上閱讀，也能透過 OPDS 與 KOReader 搭配電子閱讀器使用。它可以取代 calibre-web，且不需要先安裝 Calibre。

## 功能

### 中文支援度高

- 支援直排，標點位置正確
- 每本書可個別切換橫排或直排
- 繁簡通用搜尋，輸入繁體也能找到簡體書
- 簡體書可轉換為繁體，並保留畫線
- TXT 小說自動分章，支援 UTF-8、GBK、Big5 編碼
- 書籍資料來源包含博客來、金石堂、Readmoo、Pubu，以及 Google Books、Open Library、Goodreads、Hardcover
- 介面語言：繁體中文、简体中文、English

### 自動轉檔

支援上傳 **EPUB、PDF、MOBI、AZW3、FB2、TXT、CBZ、CBR、CB7**，除 PDF 外皆自動轉換為 EPUB。Kindle 格式的書同樣能使用畫線、搜尋、離線閱讀與 KOReader 同步，原始檔案會保留。PDF 維持原檔，以原本的版面逐頁閱讀，同樣支援畫線與書內搜尋（僅含掃描影像、沒有文字的 PDF 除外）。

### 大型書庫也能快速瀏覽

已在超過 50,000 本書的書庫上實測。採用 PostgreSQL，並針對瀏覽與搜尋最佳化索引與查詢：伺服器回應一頁書庫約 20 毫秒，多數搜尋在 50 毫秒內完成。

### 跨裝置閱讀與整合

- **[iOS app](https://apps.apple.com/app/id6761373782)**：支援 iPhone 與 iPad，可下載書籍離線閱讀，也可不連接伺服器單獨使用
- **KOReader**：內建進度同步伺服器，無須另外架設
- **OPDS**：支援 OPDS 的閱讀 app 皆可瀏覽與下載書籍，也能在 BeePub 中加入其他 OPDS 目錄
- **Calibre**：可直接連結現有書庫，僅讀取，不會修改書籍檔案與 `metadata.db`

### AI（選配）

不啟用 AI 也能使用完整的書庫與閱讀功能。MCP 不需要 API 金鑰，其他功能可使用 Gemini 或相容 OpenAI 的 API。

- 透過 [MCP](https://beepub.app/zh-tw/mcp/) 讓 Claude 等 AI 助理存取書庫，章節摘要預設只提供到目前的閱讀進度
- 閱讀夥伴，可針對正在閱讀的內容提問
- 自動標籤、章節摘要、插圖生成
- 語意搜尋與相似書籍推薦

### 閱讀與書庫管理

- **閱讀**：翻頁與連續捲動、仿真翻頁、畫線與筆記、自選字型、深色模式、連續閱讀天數
- **管理**：多書庫與使用者權限、書架、系列、標籤、批次編輯、重複書籍偵測、實體書登錄
- **版本**：同一作品的不同版本合併顯示，各自保留閱讀進度

## 線上試用

**[demo.beepub.app](https://demo.beepub.app)**：在登入頁一鍵登入（`demo` / `demodemo`）。書庫收錄約四十本中英文公版書，部分為直排。每
6 小時重置一次。

## 截圖

<table>
  <tr>
    <td width="50%"><img src="docs/src/assets/screenshots/vertical.webp" alt="直排中文書與畫線"></td>
    <td width="50%"><img src="docs/src/assets/screenshots/english.webp" alt="英文書與畫線"></td>
  </tr>
  <tr>
    <td><img src="docs/src/assets/screenshots/library.zh-TW.webp" alt="封面檢視的書庫"></td>
    <td><img src="docs/src/assets/screenshots/dark.webp" alt="深色模式的閱讀器"></td>
  </tr>
  <tr>
    <td><img src="docs/src/assets/screenshots/discover.zh-TW.webp" alt="探索頁的推薦"></td>
    <td><img src="docs/src/assets/screenshots/highlights.zh-TW.webp" alt="所有畫線和筆記集中在一頁"></td>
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

開啟 `http://localhost` 註冊，第一個帳號即為管理員，請在開放對外連線之前完成。JWT 密鑰會在第一次啟動時自動產生，存在 `data`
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

資料庫升級會在啟動時自動執行，且無法降版，升級前請[先備份](https://beepub.app/zh-tw/backup/)。

### 從原始碼建置

每個服務都附了 build context，同一份 compose 檔就能在本機建映像：

```bash
git clone https://github.com/oalieno/beepub.git && cd beepub
docker compose up -d --build
```

## 使用指南

- [Calibre](https://beepub.app/zh-tw/calibre/)：連結現有的 Calibre 書庫，從原位置讀取
- [電子閱讀器與 OPDS](https://beepub.app/zh-tw/e-readers/)：在 KOReader 等閱讀器中瀏覽與下載書籍，並同步閱讀進度
- [AI 助理（MCP）](https://beepub.app/zh-tw/mcp/)：讓 AI 助理搜尋與讀取書庫
- [反向代理與設定](https://beepub.app/zh-tw/reverse-proxy/)：自己的網域、HTTPS，以及各項設定
- [備份、還原與升級](https://beepub.app/zh-tw/backup/)，以及資料的存放位置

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
