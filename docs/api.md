# API 規格

- Base URL：`http://localhost:8000`，全部 JSON（照片上傳除外）。
- 認證：`Authorization: Bearer <token>`。標 🔒 需登入，標 🏢 需為 Manager（帳號在某個 `Verified` 管理單位有 `Active` 成員關係）。
- 錯誤一律 `{"detail": "訊息"}`：`400` 輸入錯誤、`401` 未登入、`403` 無權限、`404` 不存在、`409` 併行衝突或重複。
- 時間為 ISO 8601；`weekday` 0 = 週日；`open_time`/`close_time` 為 `"HH:MM"`。時段為半開區間 `[open_time, close_time)`：全天開放為 `00:00`–`24:00`（`24:00` 只能當關閉時間），跨午夜的時段拆成兩天各一筆，同一天的時段不可重疊（相鄰如 `08:00-12:00,12:00-17:00` 可以）。
- 資料庫 constraint 被違反時依名稱回 `400` 或 `409`（對照表在 `backend/app/errors.py`），不會回 `500`。
- 列表回傳 `{"items": [...]}`。
- 選填文字欄位送空字串 `""` 視同清空，存為 NULL。

## 共用物件

```jsonc
// Account
{ "account_id": 1, "display_name": "小明", "email": "a@b.c",
  "is_manager": true,
  "units": [{ "unit_id": 3, "unit_name": "臺北大眾捷運股份有限公司" }] }   // 僅含 Verified + Active

// ToiletSummary
{ "toilet_id": 1, "toilet_name": "...", "address": "...",
  "latitude": 25.04, "longitude": 121.53,
  "category_id": 2, "category_name": "交通", "official_grade": "特優級",
  "operation_status": "Open", "avg_rating": 4.2, "review_count": 31,   // 無評論時 avg_rating 為 null
  "is_claimed": true, "distance_m": 132 }                             // distance_m 僅附近搜尋時有

// ToiletDetail = ToiletSummary 再加：
{ "city_name": "臺北市", "district_name": "大安區", "district_id": 5,
  "floor_description": "B1", "description": "...", "visibility_status": "Public",
  "version": 3, "created_at": "...", "updated_at": "...",
  "amenities": [{ "amenity_id": 1, "amenity_name": "無障礙設施",
                  "availability_status": "Available", "note": null }],
  "opening_hours": [{ "weekday": 1, "period_no": 1, "open_time": "08:00", "close_time": "17:00" }],
  "management": { "unit_id": 3, "unit_name": "..." },                  // 未認領為 null
  "announcements": [Announcement],                                    // 僅 Published 且未過期
  "photo_count": 4,
  "is_favorite": false, "my_review": Review | null, "can_manage": false }   // 未登入時皆為 false/null

// Review
{ "review_id": 9, "toilet_id": 1, "account_id": 7, "display_name": "小明",
  "rating": 4, "content": "乾淨", "review_status": "Active",
  "created_at": "...", "updated_at": "...",
  "reply": { "reply_id": 2, "content": "感謝", "unit_name": "...",
             "created_at": "...", "updated_at": "..." } }             // 無回覆或回覆非 Active 為 null

// Photo
{ "photo_id": 1, "toilet_id": 1, "uploaded_by": 7, "display_name": "小明",
  "file_url": "/uploads/xxx.jpg", "caption": "...", "created_at": "..." }

// Announcement
{ "announcement_id": 1, "toilet_id": 1, "title": "...", "content": "...",
  "announcement_status": "Published", "published_at": "...", "expires_at": null,
  "unit_name": "..." }

// Revision
{ "revision_id": 1, "toilet_id": 1, "toilet_name": "...",
  "submitted_by": 7, "submitter_name": "小明",
  "revision_type": "UserSuggestion", "revision_status": "Pending",
  "reviewed_by": null, "reviewer_name": null,
  "submitted_at": "...", "reviewed_at": null, "decision_note": null,
  "items": [{ "item_no": 1, "field_name": "address", "old_value": "舊", "new_value": "新" }] }
```

### Revision 的 `field_name`

| field_name | 值 |
|---|---|
| `toilet_name` `address` `floor_description` `description` | 文字 |
| `latitude` `longitude` | 數字字串 |
| `category_id` | id 字串 |
| `operation_status` | `Open` / `TemporarilyClosed` / `PermanentlyClosed` |
| `amenity:<amenity_id>` | `Available` / `Unavailable` / `Unknown` |
| `hours:<weekday>` | `"08:00-12:00,13:00-17:00"`；空字串表示當日不開放；24 小時為 `"00:00-24:00"`（舊約定 `"00:00-23:59"` 仍可接受，還原歷史紀錄時會用到） |

## 認證與帳號

| Method | Path | Body | 回傳 |
|---|---|---|---|
| POST | `/auth/register` | `{email, password, display_name}` | `{token, account}`；email 重複 `409` |
| POST | `/auth/login` | `{email, password}` | `{token, account}`；錯誤 `401` |
| GET 🔒 | `/me` | | `Account` |
| PATCH 🔒 | `/me` | `{display_name}` | `Account` |
| POST 🔒 | `/me/password` | `{old_password, new_password}` | `204` |

## 參考資料

`GET /meta` →
```jsonc
{ "categories": [{ "category_id": 1, "category_name": "交通" }],
  "amenities":  [{ "amenity_id": 1, "amenity_name": "無障礙設施" }],
  "report_threshold": 3 }
```

## 廁所

| Method | Path | 說明 |
|---|---|---|
| GET | `/toilets` | 搜尋，見下 |
| GET | `/toilets/{id}` | `ToiletDetail`；`Hidden` 的廁所回 `404`（Manager 自己轄下除外）。會寫一筆 `view` 事件；帶 `?track=false` 時不寫（前端背景自動更新用） |
| POST 🔒 | `/toilets` | 新增，立即公開 |
| GET | `/toilets/{id}/reviews?limit=20&offset=0` | `Review[]`，新到舊，只含 `Active`；`limit` 上限 100 |
| GET | `/toilets/{id}/photos` | `Photo[]`，只含 `Active` |
| GET | `/toilets/{id}/revisions` | `Revision[]`，新到舊 |
| POST 🔒 | `/toilets/{id}/revisions` | 編輯，見下 |
| POST 🔒 | `/toilets/{id}/revisions/{rid}/revert` | 還原一筆 `Applied` 的修改，body `{version}`；版本號不符回 `409`（字串 detail）；該次修改的欄位之後已被再修改回 `409`（衝突 detail，見下方） |

**`GET /toilets` 參數**（`lat`+`lng` 或 `q` 至少給一種）

| 參數 | 說明 |
|---|---|
| `lat` `lng` `radius` | 中心與半徑（公尺，預設 500，上限 5000）；結果依距離排序 |
| `q` | 關鍵字，比對名稱與地址（部分比對、不分大小寫、「台」與「臺」視為相同；`%`、`_` 照字面比對）；只給 `q` 不給座標時為全域搜尋，結果沒有 `distance_m` |
| `category_id` | 類別 |
| `amenity_ids` | 逗號分隔，須全部為 `Available` |
| `open_now` | `true` 時只回目前開放中（`operation_status = Open` 且符合開放時間，以 Asia/Taipei 計） |
| `min_rating` | 最低平均評分 |
| `limit` | 預設 100，上限 300 |

只回 `visibility_status = Public`。每次呼叫寫一筆 `search` 事件到 MongoDB。

每筆搜尋結果另含 `is_favorite: boolean`，表示目前登入帳號是否已收藏此廁所；未登入時為 `false`。
附近與關鍵字搜尋皆提供此欄位，首頁列表與地圖 popup 使用既有收藏 API 直接切換收藏。

**`POST /toilets` body**
```jsonc
{ "toilet_name": "...", "address": "...", "latitude": 25.04, "longitude": 121.53,
  "category_id": 2, "floor_description": null, "description": null,
  "amenities": [{ "amenity_id": 1, "availability_status": "Available" }],
  "opening_hours": [{ "weekday": 1, "period_no": 1, "open_time": "08:00", "close_time": "17:00" }] }
```
`district_id` 由伺服器取最近一間既有廁所的行政區。回 `201 {toilet_id}`。

**`POST /toilets/{id}/revisions` body**：`{ "version": 3, "changes": [{ "field_name": "address", "new_value": "新地址" }] }`

伺服器依情況決定類型，回 `201 {revision_id, revision_type, revision_status, version}`：

| 情況 | 類型 | 狀態 | 行為 |
|---|---|---|---|
| 廁所未認領 | `DirectUserEdit` | `Applied` | 立即套用；`version` 不符回 `409` |
| 已認領，呼叫者是該廁所的 Manager | `ManagerEdit` | `Applied` | 立即套用；`version` 不符回 `409` |
| 已認領，其他使用者 | `UserSuggestion` | `Pending` | 不動正式資料，等 Manager 審核；不檢查 `version` |

## 評論、照片、收藏、檢舉

| Method | Path | Body | 說明 |
|---|---|---|---|
| PUT 🔒 | `/toilets/{id}/review` | `{rating, content}` | 新增或更新自己的評論（每人每間一則），回 `Review`；評論已因檢舉被隱藏時 `409` |
| DELETE 🔒 | `/toilets/{id}/review` | | 軟刪除自己的評論，`204`；已因檢舉被隱藏時 `409` |
| POST 🔒 | `/toilets/{id}/photos` | multipart：`file`、`caption` | 回 `201 Photo` |
| DELETE 🔒 | `/photos/{id}` | | 軟刪除自己的照片，`204`；已因檢舉被隱藏時 `409` |
| GET 🔒 | `/me/favorites` | | `ToiletSummary[]` |
| PUT 🔒 | `/favorites/{toilet_id}` | | 加入收藏，`204`（重複不報錯） |
| DELETE 🔒 | `/favorites/{toilet_id}` | | 移出收藏，`204` |
| POST 🔒 | `/reports` | `{target_type, target_id, reason}` | 見下 |
| GET 🔒 | `/me/contributions` | | 見下 |

**檢舉**：`target_type` 為 `toilet` / `review` / `photo` / `reply` / `announcement`。回 `201 {report_id, report_count, target_hidden}`。同一帳號重複檢舉同一目標回 `409`。累積達 `report_threshold` 時自動隱藏目標，並把該目標的檢舉都標為 `Resolved`。

**`GET /me/contributions`** →
```jsonc
{ "toilets": [ToiletSummary], "reviews": [Review + toilet_name],
  "photos": [Photo + toilet_name], "revisions": [Revision] }
```

## 管理單位 🏢

| Method | Path | Body | 說明 |
|---|---|---|---|
| GET | `/manager/toilets?unit_id=&q=&limit=50&offset=0` | | 轄下廁所：`ToiletSummary` + `unit_id`、`unit_name`、`pending_revisions`；`unit_id` 不給代表所屬的全部單位 |
| POST | `/manager/claims` | `{toilet_id, unit_id}` | 認領，`201 {management_id}`；已被認領回 `409`。認領與解除管理都會讓 `toilet.version` 加 1 |
| DELETE | `/manager/claims/{toilet_id}` | | 解除管理（關係改為 `Ended`），`204` |
| GET | `/manager/revisions?status=Pending` | | 轄下廁所的 `Revision[]`；`status` 為 `Pending` / `Applied` / `Rejected`。`Pending` 的建議另有 `is_stale`（任一項目的 `old_value` 與目前值不同），每個 item 另有 `current_value` |
| POST | `/manager/revisions/{id}/approve` | `{decision_note?, force?}` | 核准並套用；非 `Pending` 回 `409`（字串 detail）。建議送出後資料已被修改且 `force` 不為 `true` 時回 `409`（衝突 detail），資料與狀態不變；`force: true` 時覆蓋，`decision_note` 前面加上 `[覆蓋較新的值] ` |
| POST | `/manager/revisions/{id}/reject` | `{decision_note?}` | 拒絕；非 `Pending` 回 `409` |
| PUT | `/manager/reviews/{review_id}/reply` | `{content}` | 新增或更新回覆；回覆已因檢舉被隱藏時 `409` |
| DELETE | `/manager/reviews/{review_id}/reply` | | 軟刪除回覆，`204`；已因檢舉被隱藏時 `409` |
| GET | `/manager/toilets/{id}/announcements` | | 該廁所全部公告（含 Draft、Archived） |
| POST | `/manager/toilets/{id}/announcements` | `{title, content, announcement_status, expires_at?}` | `announcement_status` 為 `Draft` 或 `Published` |
| PATCH | `/manager/announcements/{id}` | 上列欄位任意子集 | 只更新有出現在 body 的欄位；`expires_at: null` 為清除期限；改為 `Archived` 即下架；已發布過的公告改回 `Draft` 回 `400`（`ck_announcement_published_pair`） |
| GET | `/manager/stats?unit_id=` | | 見下；`unit_id` 不給代表所屬的全部單位 |

**衝突 detail**（核准過期建議、還原衝突）：`detail` 是物件而不是字串。比較時空字串與 `null` 相同，開放時間的 `23:59`（舊約定）視為 `24:00`。

```jsonc
{ "detail": { "message": "建議送出後資料已被修改，請確認後再核准",   // 還原："這些欄位之後已有其他修改，無法還原"
              "conflicts": [{ "field_name": "floor_description",
                               "expected": "B1",        // 核准：建議時的值（old_value）；還原：該次修改寫入的值（new_value）
                               "current_value": "M1",   // 目前值
                               "new_value": "S1" }] } }  // 該筆項目的 new_value
```

核准、拒絕、回覆、公告等寫入，會在同一個 transaction 內鎖住廁所（`FOR SHARE`）後重新確認管理權；若同時有人解除管理或停用成員資格，等對方 commit 後回 `403`。

**`GET /manager/stats`** →
```jsonc
{ "summary": { "toilet_count": 368, "review_count": 9120, "avg_rating": 4.1,
               "low_rating_ratio": 0.08, "pending_revisions": 4 },   // low = rating <= 2
  "toilets": [{ "toilet_id": 1, "toilet_name": "...", "avg_rating": 3.2,
                "review_count": 40, "low_rating_ratio": 0.3, "recent_avg_rating": 2.9 }],  // 近 90 天；依 avg_rating 由低到高，最多 50 筆
  "trend": [{ "month": "2026-07", "avg_rating": 4.0, "review_count": 310 }] }   // 近 12 個月
```

## MongoDB 行為紀錄

資料庫 `toilet_logs`，collection `events`：

```jsonc
{ "type": "search", "ts": ISODate, "account_id": 7,          // 未登入為 null
  "lat": 25.04, "lng": 121.53, "radius": 500, "q": null,
  "filters": { "category_id": 2, "amenity_ids": [1], "open_now": true, "min_rating": 4 },  // 只放有給的條件
  "result_count": 0 }

{ "type": "view", "ts": ISODate, "account_id": 7, "toilet_id": 1 }
```
