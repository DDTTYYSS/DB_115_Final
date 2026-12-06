"""MongoDB 行為紀錄（collection `events`）。寫入失敗不影響 API。"""
import logging
from datetime import datetime, timezone

from pymongo import MongoClient

from .config import MONGO_DB, MONGO_URL

log = logging.getLogger("mongo")

_client = MongoClient(MONGO_URL, serverSelectionTimeoutMS=500, connectTimeoutMS=500)
events = _client[MONGO_DB]["events"]


def ensure_indexes() -> None:
    try:
        events.create_index([("type", 1), ("ts", -1)])
        events.create_index([("toilet_id", 1), ("ts", -1)], sparse=True)
    except Exception as exc:  # Mongo 沒開也要能啟動
        log.warning("mongo index skipped: %s", exc)


def log_event(event_type: str, account_id: int | None, **fields) -> None:
    try:
        events.insert_one({"type": event_type, "ts": datetime.now(timezone.utc),
                           "account_id": account_id, **fields})
    except Exception as exc:
        log.warning("mongo write skipped: %s", exc)
