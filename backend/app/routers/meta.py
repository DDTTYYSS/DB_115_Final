from fastapi import APIRouter

from ..config import REPORT_HIDE_THRESHOLD
from ..db import tx

router = APIRouter(tags=["meta"])


@router.get("/meta")
def meta():
    with tx() as conn:
        categories = conn.execute(
            "SELECT category_id, category_name FROM toilet_category ORDER BY category_id").fetchall()
        amenities = conn.execute(
            "SELECT amenity_id, amenity_name FROM amenity ORDER BY amenity_id").fetchall()
    return {"categories": categories, "amenities": amenities,
            "report_threshold": REPORT_HIDE_THRESHOLD}
