# 输入 JSON（V3.0）

数据由外部采集。脚本不联网。测试夹具是虚构数据。

```json
{
  "report_type": "closing",
  "report_date": "2026-11-25",
  "market_open_day": true,
  "banner": "",
  "collection_status": "已核验可访问来源，部分字段缺失",
  "missing_items": ["某证券行情未取得"],
  "stocks": [{
    "code": "600000",
    "name": "浦发银行",
    "market": "SSE",
    "type": "holding",
    "quote": {"close": 10.1, "change_pct": 1.2, "as_of": "2026-11-25 15:00", "source_url": "https://example.com/quote", "verified": true},
    "announcements": [{"title": "公告标题", "published_at": "2026-11-25 08:00", "summary": "公告里的事实", "url": "https://example.com/notice", "verified": true}],
    "risk_facts": [{"fact": "已披露且仍有效的状态", "active": true, "as_of": "2026-11-25", "source_url": "https://example.com/risk", "verified": true}],
    "financials": [{"period": "2026年三季报", "revenue": "100亿元", "revenue_yoy": "1%", "net_profit": "10亿元", "net_profit_yoy": "1%", "as_of": "2026-11-25", "source_url": "https://example.com/fin", "verified": true}],
    "dragon_tiger": [{"reason": "交易所披露的上榜原因", "as_of": "2026-11-25", "source_url": "https://example.com/lhb", "verified": true}]
  }],
  "calendar": [{"date": "2026-11-27", "name": "业绩说明会", "description": "公告披露的时间", "source_url": "https://example.com/cal", "verified": true}],
  "market": {
    "indices": [{"name": "上证指数", "change_pct": "+0.4%", "as_of": "2026-11-25 15:00", "source_url": "https://example.com/idx", "verified": true}],
    "advancers": {"value": 2000, "as_of": "2026-11-25 15:00", "source_url": "https://example.com/stats", "verified": true},
    "decliners": {"value": 2500, "as_of": "2026-11-25 15:00", "source_url": "https://example.com/stats", "verified": true},
    "limit_up": {"value": 40, "as_of": "2026-11-25 15:00", "source_url": "https://example.com/stats", "verified": true},
    "limit_down": {"value": 8, "as_of": "2026-11-25 15:00", "source_url": "https://example.com/stats", "verified": true},
    "turnover": {"value": "1.8万亿元", "as_of": "2026-11-25 15:00", "source_url": "https://example.com/stats", "verified": true}
  },
  "relation_records": [],
  "consistency_records": []
}
```

## 规则
- `report_type`：`pre_market` / `midday` / `closing`。`report_date`：`YYYY-MM-DD`。
- `market_open_day` 只有核实开市才是 `true`。`false` 写休市。缺失不能当成开市。
- 事实要有 `verified: true`、http(s) 链接、时间。公告用 `url`，其余用 `source_url`。
- 午间和收盘的行情、市场统计，日期必须等于报告日。过期行情整段作废。
- 名单最多 30 只。`type` 只有 `holding` 或 `watchlist`。
- `change_pct` 可以是数字或带百分号的字符串。绝对值达到 5，或文本里有「涨停」「跌停」，午间/收盘才标今日异动。
- 龙虎榜可以带席位字段，渲染会丢掉，只留 `reason` 和链接。
- 关联、交叉核查的输入与 V2.2 相同。交叉核查若要挂到某一只的追问上，`fact_key` 或记录里带上证券代码。

## 比较
同一 `report_type` 的上一份成功报告作为基线。
比较键：
- 公告：代码 + URL（与 V2.2 相同）
- 风险：代码 + 事实文本（与 V2.2 相同）
- 财报、龙虎榜、关联：代码 + 来源（V3 起）

行情不进比较，避免每天都被写成「新增」。异动只看当天幅度。
第一次没有基线时，三行写「建立基线」，不把旧闻叫新增。

## 事件
`track-events` 的数组与 V2.2 相同。`subject` 要稳定，不能每次换成新标题。
状态只写公告里写明的状态。不确定就写「状态未明确」。

## 输出
`render` 写出 Markdown、同名 `.brief.json`，以及可选 HTML。
追问读 `.brief.json`，不要重新对比数据库，否则刚落库的基线会把「新增」洗掉。
