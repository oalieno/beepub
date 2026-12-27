---
title: AI 助理（MCP）
description: 透過 MCP 讓 Claude Code、Codex 等 AI 助理搜尋書庫、閱讀章節，並取得畫線與筆記。
---

BeePub 內建 MCP（Model Context Protocol）伺服器，AI 助理可透過它查詢書庫。所有工具皆為唯讀，且不需要在 BeePub 設定 AI 金鑰。

## 連接助理

1. 開啟**個人 → API Token**，輸入名稱並按下**建立**。
2. 複製顯示的 token。Token 只會顯示一次。
3. 在同一個視窗選擇使用的助理，複製設定並套用。

Claude Code 使用以下指令：

```bash
claude mcp add --transport http beepub https://reader.example.com/mcp \
  --header "Authorization: Bearer bpk_..."
```

這項設定只適用於執行指令時所在的專案，加上 `--scope user` 則適用於所有專案。

Codex 則將以下內容加入 `~/.codex/config.toml`：

```toml
[mcp_servers.beepub]
url = "https://reader.example.com/mcp"
http_headers = { Authorization = "Bearer bpk_..." }
```

其他助理需支援以 HTTP 連線的 MCP 伺服器（streamable HTTP），並能在請求中加入 `Authorization` 標頭；BeePub 不提供 OAuth 登入。在雲端執行的助理由其供應商的伺服器連線，因此 BeePub 必須能以 HTTPS 從網際網路連線。

## 助理可以做什麼

- 以書名、作者、系列或標籤搜尋書籍，書名不必完全正確
- 依閱讀狀態列出書籍，或尋找相似的書籍
- 查看單本書籍的資料、閱讀進度、目錄與章節摘要
- 在整個書庫或單本書籍的內文中搜尋段落
- 讀取章節內文
- 取得畫線，以及畫線上的筆記

Token 的範圍與所屬帳號相同，只能存取該帳號可看到的書庫，以及該帳號的閱讀進度與畫線。Token 不能用於登入網頁或 OPDS。不再使用時，可在**個人 → API Token** 撤銷，撤銷後立即失效。

變更密碼時，可選擇一併撤銷所有 token；由管理員重設密碼時，則會全部撤銷。撤銷後，請為助理建立新的 token。

助理讀取的內文、畫線與筆記會傳送至該助理的供應商，並適用其條款。

## 章節摘要

章節摘要由 BeePub 的 AI 功能產生，需先在**管理 → 設定**中完成**標籤 AI** 的設定。助理查看書籍時，若已讀的章節尚無摘要，BeePub 會透過該 AI 服務在背景產生。

為避免劇透，摘要預設只提供到目前閱讀位置之前的章節，沒有閱讀紀錄的書籍則不提供。BeePub 會指示助理，僅在使用者明確要求時才取得整本書的摘要。

此限制只適用於摘要。讀取章節與搜尋內文不受閱讀進度限制，結果可能包含尚未讀到的內容。

## 搜尋內文

預設尋找包含相同文字的段落。在大型書庫中，搜尋所有書籍可能逾時，此時請指定單本書籍。

若在**管理 → 設定**中完成**嵌入 AI** 的設定，並在**管理 → 工作**執行 **Embedding**，助理也能依語意尋找段落。
