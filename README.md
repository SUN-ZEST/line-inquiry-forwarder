# LINE@ 詢價自動轉發程式

客戶在 LINE@ 私訊詢價 → 自動轉到**企業微信詢價群**（遮蔽電話/Email、不含客戶名稱）→ 同時在 **LINE 紀錄群組**留一筆紀錄（含客戶名稱、時間、單號）。

每筆詢價會有一個單號（例如 `Q1214-164429`），微信群回覆時附上單號，就能對回是哪位客戶。

## 設定步驟

### 1. LINE 官方帳號開啟 Messaging API
1. 到 LINE Official Account Manager → 設定 → Messaging API → 啟用（會建立一個 channel）。
2. 到 [LINE Developers](https://developers.line.biz/) → 找到這個 channel：
   - Basic settings → 複製 **Channel secret**
   - Messaging API → 發行 **Channel access token (long-lived)**
   - Messaging API → 開啟 **Allow bot to join group chats**
3. 回到 Official Account Manager → 回應設定：
   - **Webhook：開啟**
   - **聊天：保持開啟**（這樣你還是可以照常手動回覆客戶）

### 2. 企業微信群機器人
企業微信詢價群 → 右上角「…」→ 群機器人 → 新增 → 複製 **Webhook 網址**。

### 3. 部署到雲端主機
任選一個支援 Python 的服務（例如 Render、Railway、Google Cloud Run）：
- 上傳這個資料夾
- 安裝指令：`pip install -r requirements.txt`
- 啟動指令：`gunicorn app:app --bind 0.0.0.0:$PORT`
- 環境變數：照 `env.example` 填入

> 建議選「不會休眠」的方案。免費方案閒置後會休眠，第一則訊息可能延遲或漏掉。

### 4. 設定 Webhook 網址
LINE Developers → Messaging API → Webhook URL 填：
`https://你的網址/callback` → 按 Verify → 開啟 **Use webhook**。

### 5. 取得 LINE 紀錄群組 ID
1. 把你的 LINE 官方帳號拉進紀錄群組。
2. 在群組裡打 `/groupid`，機器人會回覆群組 ID（C 開頭）。
3. 把它填進環境變數 `LINE_LOG_GROUP_ID`，重新啟動程式。

### 6. 測試
用另一個 LINE 帳號私訊你的官方帳號：「iPhone 13 電池多少錢？」→ 微信群和 LINE 紀錄群都應該收到。

## 調整
- **判斷詢價的關鍵字**：改環境變數 `INQUIRY_KEYWORDS`（逗號分隔）。
- **全部訊息都轉發**：`FORWARD_ALL=true`。

## 注意
- 往 LINE 紀錄群組推送的每則訊息，都會算進官方帳號每月的訊息額度，詢價量大的話要確認方案。
- 目前只轉文字訊息，客戶傳的圖片不會轉。
- 企業微信群機器人每分鐘最多傳 20 則。
