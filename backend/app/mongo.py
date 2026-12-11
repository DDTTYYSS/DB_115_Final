"""MongoDB 行為紀錄（collection `events`）。寫入失敗不影響 API。"""
import logging
from datetime import datetime, timezone

from pymongo import MongoClient

from .config import MONGO_DB, MONGO_URL

log = logging.getLogger("mongo")

# 行為紀錄的保存期限。account_id 加上座標與時間屬於個人資料，不無限期保存；
# 分析（db/analytics_mongo.js）只用最近 90 天，留 365 天足夠。
RETENTION_DAYS = 365

_client = MongoClient(MONGO_URL, serverSelectionTimeoutMS=500, connectTimeoutMS=500)
events = _client[MONGO_DB]["events"]


def ensure_indexes() -> None:
    try:
        # 與 db/seed/generate.py 建立（也就是備份裡）的索引相同，還原後不會出現重複的索引
        events.create_index([("type", 1), ("ts", 1)])            # 依類型與時間範圍篩選（N1–N3）
        events.create_index([("type", 1), ("toilet_id", 1)])     # 某間廁所的瀏覽紀錄
        # TTL index：MongoDB 在背景自動刪除 ts 超過保存期限的文件
        events.create_index("ts", expireAfterSeconds=RETENTION_DAYS * 24 * 3600, name="ts_ttl")
    except Exception as exc:  # Mongo 沒開也要能啟動
        log.warning("mongo index skipped: %s", exc)


def log_event(event_type: str, account_id: int | None, **fields) -> None:
    try:
        events.insert_one({"type": event_type, "ts": datetime.now(timezone.utc),
                           "account_id": account_id, **fields})
    except Exception as exc:
        log.warning("mongo write skipped: %s", exc)
