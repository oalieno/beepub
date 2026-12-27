---
title: Calibre
description: 將現有的 Calibre 書庫連結至 BeePub 的步驟、Calibre 後續變更的更新方式，以及連結後的限制。
---

BeePub 可以連結現有的 Calibre 書庫，直接從原位置讀取書籍，不會寫入 Calibre 的資料夾。

BeePub 讀取具有 EPUB 或 PDF 格式的書籍，兩者皆有時使用 EPUB。若書籍在 Calibre 中只有其他格式，請先在 Calibre 轉換為 EPUB。

## 連結書庫

1. 在 `docker-compose.yml` 所在的資料夾建立 `docker-compose.override.yml`，將 Calibre 書庫（包含 `metadata.db` 的資料夾）以唯讀方式掛載至 `backend` 與 `worker`：

   ```yaml
   services:
     backend:
       volumes:
         - /path/to/calibre:/calibre:ro
     worker:
       volumes:
         - /path/to/calibre:/calibre:ro
   ```

   `/path/to/calibre` 是書庫在伺服器上的路徑。若書庫位於另一台電腦，請先將該資料夾掛載至伺服器。

2. 執行 `docker compose up -d` 套用設定。

3. 開啟**管理 → Calibre**，點選書庫右側的連結圖示，輸入**書庫名稱**並選擇方式：

   - **同步**：書籍留在 Calibre 的資料夾，並隨 Calibre 的變更更新。
   - **複製進 BeePub**：將書籍檔案複製到 BeePub，成為一般書庫，之後不再隨 Calibre 更新。

   若不希望其他帳號看到這個書庫，請關閉**新帳號可以看到這個書庫**。此時只有管理員能看到，詳見[設定書庫的可見範圍](/zh-tw/install/#設定書庫的可見範圍)。

4. 按下**連結並同步**或**連結並複製**。進度會顯示在同一頁，書籍較多時需要一段時間。

使用 Portainer 等 compose 介面時，可直接修改 stack 定義：`backend` 與 `worker` 中各有一行已註解的 Calibre 設定，取消註解並填入路徑即可。

### 連結多個書庫

將每個書庫掛載為 `/calibre` 下的子資料夾，再逐一連結。`backend` 與 `worker` 都需要加入：

```yaml
volumes:
  - /path/to/novels:/calibre/novels:ro
  - /path/to/comics:/calibre/comics:ro
```

若所有書庫都在同一個資料夾下，掛載該資料夾即可。BeePub 會在 `/calibre` 及其下一層資料夾中尋找書庫。

連結後請勿變更書庫在容器中的路徑，否則 BeePub 無法讀取其中的書籍。若日後可能加入其他書庫，建議一開始就掛載為子資料夾。

## Calibre 的後續變更

以**同步**方式連結的書庫，BeePub 每分鐘檢查一次 Calibre 是否有變更，並更新下列內容：

- 新增的書籍
- 書名、作者、出版社、出版日期、ISBN、簡介、系列、標籤與封面
- 編輯過或重新轉換的書籍檔案
- 刪除的書籍：在 Calibre 刪除後，BeePub 也會移除該書，包括所有使用者的閱讀進度、畫線與筆記

若 Calibre 書庫暫時無法讀取，例如網路資料夾未掛載，BeePub 不會因此移除書籍。

如需停止自動更新，請在**管理 → Calibre** 關閉該書庫的**自動**。點選書庫右側的同步圖示，或按下**立即全部同步**，則可隨時手動更新。

## 與一般書庫的差異

連結的書籍同樣可以閱讀、畫線、搜尋、加入書架，以及透過 [OPDS](/zh-tw/e-readers/) 下載。在 BeePub 修改的書籍資料與封面只儲存在 BeePub，不會寫回 Calibre。

以**同步**方式連結的書庫，書籍檔案由 Calibre 管理，因此無法在 BeePub 進行下列操作：

- 上傳書籍，或從 OPDS 目錄匯入書籍
- 移動或刪除書籍
- 將簡體書轉成繁體

若需要這些功能，可在**管理 → Calibre** 使用書庫右側的圖示（**改為 BeePub 書庫…**），將書籍檔案複製到 BeePub。閱讀進度與畫線會保留，之後不再隨 Calibre 更新，且無法復原。

如需取消連結，請在 BeePub 刪除該書庫。Calibre 的檔案不受影響，但該書庫的閱讀進度與畫線會一併刪除。

BeePub 的[備份](/zh-tw/backup/)不包含以**同步**方式連結的書籍檔案，請另外備份 Calibre 的資料夾。
