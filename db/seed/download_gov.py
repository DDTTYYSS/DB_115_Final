"""下載環境部「全國公廁建檔資料」(政府資料開放平臺 dataset 30794)。

下載連結（含平臺公開的 api_key）在執行時由 data.gov.tw 的 metadata 取得，
再以 offset 分頁抓完整份資料，輸出為 db/seed/raw/toilets_moenv.csv。

    python db/seed/download_gov.py
"""
import csv
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

META_URL = "https://data.gov.tw/api/v2/rest/dataset/30794"
OUT = Path(__file__).parent / "raw" / "toilets_moenv.csv"
PAGE = 1000
FIELDS = ["number", "name", "county", "areacode", "village", "address",
          "administration", "exec", "latitude", "longitude", "grade",
          "type2", "type", "diaper"]


def get_json(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    for attempt in range(5):
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:  # 平臺偶爾逾時，退避重試
            if attempt == 4:
                raise
            print(f"  retry ({exc})", file=sys.stderr)
            time.sleep(2 * (attempt + 1))


def base_url() -> tuple[str, dict]:
    meta = get_json(META_URL)["result"]
    for dist in meta["distribution"]:
        if dist["resourceFormat"].upper() == "JSON":
            parts = urllib.parse.urlsplit(dist["resourceDownloadUrl"])
            query = dict(urllib.parse.parse_qsl(parts.query))
            return f"{parts.scheme}://{parts.netloc}{parts.path}", query
    raise SystemExit("找不到 JSON 下載連結")


def main() -> None:
    url, query = base_url()
    query.update({"limit": str(PAGE), "format": "JSON", "sort": "number"})
    rows: dict[str, dict] = {}
    offset = 0
    while True:
        query["offset"] = str(offset)
        page = get_json(f"{url}?{urllib.parse.urlencode(query)}")
        if isinstance(page, dict):
            page = page.get("records", [])
        if not page:
            break
        for rec in page:
            rows[rec["number"]] = rec
        offset += len(page)
        print(f"  {offset} 筆", file=sys.stderr)
        if len(page) < PAGE:
            break
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        for number in sorted(rows):
            writer.writerow(rows[number])
    print(f"完成：{len(rows)} 筆 -> {OUT}")


if __name__ == "__main__":
    main()
