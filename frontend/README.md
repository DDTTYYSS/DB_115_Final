# Frontend

React + Vite + Leaflet（OpenStreetMap 圖磚，不需要 API key）。一般使用者與管理單位共用同一個前端，登入後依權限顯示不同功能。

```bash
cd frontend
npm install
npm run dev                    # http://localhost:5173
npm run dev -- --port 5174     # 第二個前端，展示併行控制時用
```

- 後端位址讀 `VITE_API_URL`（預設 `http://localhost:8000`），可複製 `.env.example` 為 `.env` 修改。
- 登入 token 存在 `sessionStorage`，所以同一個瀏覽器的兩個分頁可以登入不同帳號。
- API 呼叫全部集中在 `src/api.js`，規格見 `../docs/api.md`。

| 路徑 | 頁面 |
|---|---|
| `/` | 地圖搜尋（附近、篩選、關鍵字） |
| `/toilets/:id` | 廁所頁面：資訊、公告、照片、評論與回覆、收藏、檢舉、認領 |
| `/toilets/:id/edit` | 編輯（未認領直接套用；已認領送出建議；Manager 直接維護） |
| `/toilets/:id/revisions` | 修改紀錄與還原 |
| `/toilets/new` | 新增廁所 |
| `/favorites`、`/contributions`、`/profile` | 我的收藏、我的貢獻、帳號設定 |
| `/manager` | 轄下廁所 |
| `/manager/revisions` | 編輯建議審核 |
| `/manager/toilets/:id/announcements` | 公告管理 |
| `/manager/stats` | 轄下廁所統計 |
