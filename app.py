"""
LINE@ 詢價自動轉發程式

流程：
  客戶在 LINE@（官方帳號）私訊 → 判斷是不是詢價
    → 轉到「企業微信」詢價群（群機器人，客戶個資已遮蔽）
    → 在「LINE 紀錄群組」留一筆紀錄（含客戶名稱，方便你回頭找人）

所有金鑰都放在環境變數，不要寫死在程式裡。
"""

import base64
import hashlib
import hmac
import logging
import os
import re
from datetime import datetime, timedelta, timezone

import requests
from flask import Flask, abort, request

# ---------- 設定（環境變數） ----------
CHANNEL_SECRET = os.environ.get("LINE_CHANNEL_SECRET", "").strip()
CHANNEL_TOKEN = os.environ.get("LINE_CHANNEL_ACCESS_TOKEN", "").strip()
LINE_LOG_GROUP_ID = os.environ.get("LINE_LOG_GROUP_ID", "").strip()
WECOM_WEBHOOK_URL = os.environ.get("WECOM_WEBHOOK_URL", "").strip()

DEFAULT_KEYWORDS = "多少,價格,價錢,報價,幾錢,怎麼賣,怎麼算,售價,批價,批發價,單價,price,how much"
KEYWORDS = [
    k.strip().lower()
    for k in os.environ.get("INQUIRY_KEYWORDS", DEFAULT_KEYWORDS).split(",")
    if k.strip()
]
# true = 客戶傳的每一則文字都轉發，不判斷關鍵字
FORWARD_ALL = os.environ.get("FORWARD_ALL", "false").lower() == "true"

TZ = timezone(timedelta(hours=8))  # 台灣時間
LINE_API = "https://api.line.me/v2/bot"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("forwarder")

app = Flask(__name__)

# ---------- 工具 ----------
PHONE_RE = re.compile(r"(?:\+?886[-\s]?|0)9\d{2}[-\s]?\d{3}[-\s]?\d{3}")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def mask_personal_info(text: str) -> str:
    """把手機號碼、Email 遮掉，再轉到微信群。"""
    text = PHONE_RE.sub("[電話已隱藏]", text)
    text = EMAIL_RE.sub("[Email已隱藏]", text)
    return text


def is_inquiry(text: str) -> bool:
    if FORWARD_ALL:
        return True
    lowered = text.lower()
    return any(k in lowered for k in KEYWORDS)


def verify_signature(body: bytes, signature: str) -> bool:
    if not CHANNEL_SECRET or not signature:
        return False
    digest = hmac.new(CHANNEL_SECRET.encode(), body, hashlib.sha256).digest()
    expected = base64.b64encode(digest).decode()
    return hmac.compare_digest(expected, signature)


def line_headers() -> dict:
    return {
        "Authorization": f"Bearer {CHANNEL_TOKEN}",
        "Content-Type": "application/json",
    }


def get_display_name(user_id: str) -> str:
    try:
        r = requests.get(f"{LINE_API}/profile/{user_id}", headers=line_headers(), timeout=5)
        if r.ok:
            return r.json().get("displayName", "（未知）")
    except requests.RequestException as e:
        log.warning("取得客戶名稱失敗: %s", e)
    return "（未知）"


def line_push(to: str, text: str) -> bool:
    payload = {"to": to, "messages": [{"type": "text", "text": text[:4900]}]}
    try:
        r = requests.post(f"{LINE_API}/message/push", headers=line_headers(), json=payload, timeout=10)
        if not r.ok:
            log.error("LINE 推播失敗 %s: %s", r.status_code, r.text)
        return r.ok
    except requests.RequestException as e:
        log.error("LINE 推播錯誤: %s", e)
        return False


def line_reply(reply_token: str, text: str) -> None:
    payload = {"replyToken": reply_token, "messages": [{"type": "text", "text": text}]}
    try:
        requests.post(f"{LINE_API}/message/reply", headers=line_headers(), json=payload, timeout=10)
    except requests.RequestException as e:
        log.error("LINE 回覆錯誤: %s", e)


def wecom_send(text: str) -> bool:
    """企業微信群機器人。內容上限 2048 bytes，超過就截斷。"""
    if not WECOM_WEBHOOK_URL:
        log.error("沒有設定 WECOM_WEBHOOK_URL")
        return False
    data = text.encode("utf-8")
    if len(data) > 2000:
        text = data[:2000].decode("utf-8", errors="ignore") + "…"
    payload = {"msgtype": "text", "text": {"content": text}}
    try:
        r = requests.post(WECOM_WEBHOOK_URL, json=payload, timeout=10)
        ok = r.ok and r.json().get("errcode") == 0
        if not ok:
            log.error("企業微信發送失敗: %s", r.text)
        return ok
    except (requests.RequestException, ValueError) as e:
        log.error("企業微信錯誤: %s", e)
        return False


# ---------- 主流程 ----------
def handle_customer_inquiry(user_id: str, text: str) -> None:
    now = datetime.now(TZ)
    inquiry_id = "Q" + now.strftime("%m%d-%H%M%S")
    name = get_display_name(user_id)

    masked = mask_personal_info(text)

    # 1) 有設定企業微信才自動推送；沒設定就留給排程轉到個人微信群
    if WECOM_WEBHOOK_URL:
        wecom_ok = wecom_send(
            f"【詢價 {inquiry_id}】\n{masked}\n—— 回覆時請附上單號 {inquiry_id}"
        )
        status = "已轉微信群" if wecom_ok else "⚠️ 轉微信群失敗，請手動處理"
    else:
        wecom_ok = False
        status = "待轉微信"

    # 2) 在 LINE 紀錄群組留紀錄（含客戶名稱，方便對單）
    if LINE_LOG_GROUP_ID:
        line_push(
            LINE_LOG_GROUP_ID,
            f"📋 詢價紀錄 {inquiry_id}\n"
            f"時間：{now:%Y/%m/%d %H:%M}\n"
            f"客戶：{name}\n"
            f"內容：{text}\n"
            f"轉微信用：{masked}\n"
            f"狀態：{status}",
        )
    else:
        log.warning("沒有設定 LINE_LOG_GROUP_ID，略過 LINE 紀錄")

    log.info("處理詢價 %s，微信=%s", inquiry_id, wecom_ok)


def handle_event(event: dict) -> None:
    source = event.get("source", {})
    src_type = source.get("type")

    # 機器人被拉進群組時，把群組 ID 印在記錄裡
    if event.get("type") == "join" and src_type == "group":
        log.info("已加入群組，groupId = %s", source.get("groupId"))
        return

    if event.get("type") != "message" or event.get("message", {}).get("type") != "text":
        return

    text = event["message"]["text"].strip()

    # 在群組裡打 /groupid，機器人會回覆這個群組的 ID（設定用）
    if src_type == "group":
        if text == "/groupid":
            line_reply(event["replyToken"], f"這個群組的 ID：\n{source.get('groupId')}")
        return

    # 只處理客戶一對一私訊
    if src_type == "user" and is_inquiry(text):
        handle_customer_inquiry(source["userId"], text)


@app.post("/callback")
def callback():
    body = request.get_data()
    if not verify_signature(body, request.headers.get("X-Line-Signature", "")):
        if not CHANNEL_SECRET:
            log.error("簽章驗證失敗：Render 沒有讀到 LINE_CHANNEL_SECRET（名稱打錯或沒存）")
        else:
            log.error("簽章驗證失敗：LINE_CHANNEL_SECRET 跟這個 LINE 帳號對不上（目前長度 %d，正確應為 32）",
                      len(CHANNEL_SECRET))
        abort(400)
    for event in (request.get_json(silent=True) or {}).get("events", []):
        try:
            handle_event(event)
        except Exception:  # 單一事件出錯不影響其他事件
            log.exception("處理事件失敗")
    return "OK"


@app.get("/")
def health():
    # 只顯示「有沒有設定、長度」，不會露出金鑰內容
    def state(v, expect=None):
        if not v:
            return "❌ 沒有設定"
        if expect and len(v) != expect:
            return f"⚠️ 有設定，但長度 {len(v)}（應為 {expect}）"
        return f"✅ 已設定（長度 {len(v)}）"

    return (
        "LINE 詢價轉發程式運作中<br><br>"
        f"LINE_CHANNEL_SECRET：{state(CHANNEL_SECRET.strip(), 32)}<br>"
        f"LINE_CHANNEL_ACCESS_TOKEN：{state(CHANNEL_TOKEN)}<br>"
        f"LINE_LOG_GROUP_ID：{state(LINE_LOG_GROUP_ID)}"
    )


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
