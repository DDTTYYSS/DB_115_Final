// MongoDB 分析（行為資料）。
//   docker compose exec -T mongo mongosh --quiet toilet_logs < db/analytics_mongo.js

// ---------------------------------------------------------------------------
// N1. 缺廁所熱點：把搜尋位置切成約 1 公里的網格，找出「搜尋次數多、但結果很少」的區域。
//     用途：這些地方有需求卻沒有供給，是增設公廁或邀請店家加入的優先地點。
// ---------------------------------------------------------------------------
const since = new Date(Date.now() - 90 * 24 * 3600 * 1000);
print("== N1 缺廁所熱點（近 90 天）");
db.events.aggregate([
  { $match: { type: "search", ts: { $gte: since }, lat: { $ne: null } } },
  { $group: {
      _id: { lat: { $round: ["$lat", 2] }, lng: { $round: ["$lng", 2] } },
      searches:     { $sum: 1 },
      avg_results:  { $avg: "$result_count" },
      zero_results: { $sum: { $cond: [{ $eq: ["$result_count", 0] }, 1, 0] } },
      users:        { $addToSet: "$account_id" },
  } },
  { $match: { searches: { $gte: 50 }, avg_results: { $lt: 2 } } },
  { $project: {
      _id: 0, lat: "$_id.lat", lng: "$_id.lng", searches: 1,
      avg_results: { $round: ["$avg_results", 2] },
      zero_ratio:  { $round: [{ $divide: ["$zero_results", "$searches"] }, 2] },
      distinct_users: { $size: "$users" },
  } },
  { $sort: { searches: -1 } },
  { $limit: 20 },
]).forEach(doc => print(JSON.stringify(doc)));

// ---------------------------------------------------------------------------
// N2. 篩選條件的使用情況與落空率：使用者最常用哪些篩選，哪些篩選最常找不到結果。
//     用途：落空率高的條件（例如無障礙、尿布臺）代表該類設施不足或資料不全。
// ---------------------------------------------------------------------------
print("== N2 各篩選條件的使用次數與落空率");
db.events.aggregate([
  { $match: { type: "search" } },
  { $project: { result_count: 1, used: { $objectToArray: "$filters" } } },
  { $unwind: "$used" },
  { $group: {
      _id: "$used.k",
      searches: { $sum: 1 },
      empty:    { $sum: { $cond: [{ $eq: ["$result_count", 0] }, 1, 0] } },
  } },
  { $project: { _id: 0, filter: "$_id", searches: 1,
                empty_ratio: { $round: [{ $divide: ["$empty", "$searches"] }, 3] } } },
  { $sort: { searches: -1 } },
]).forEach(doc => print(JSON.stringify(doc)));

// ---------------------------------------------------------------------------
// N3. 瀏覽量最高的廁所（近 30 天）；toilet_id 可再回 PostgreSQL 對照評分與管理單位。
// ---------------------------------------------------------------------------
print("== N3 近 30 天瀏覽量最高的廁所");
db.events.aggregate([
  { $match: { type: "view", ts: { $gte: new Date(Date.now() - 30 * 24 * 3600 * 1000) } } },
  { $group: { _id: "$toilet_id", views: { $sum: 1 } } },
  { $sort: { views: -1 } },
  { $limit: 10 },
]).forEach(doc => print(JSON.stringify(doc)));
