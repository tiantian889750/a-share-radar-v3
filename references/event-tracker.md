---
name: event-tracker
display_name: 重大事件追踪
description: 把同一事项的多次公告收成一条时间线，并提供每只股票最近三次变化。
version: 3.0.0
---

# 重大事件追踪
只收名单内、已核验的官方公告。`event_id` 优先；否则用代码 + 稳定的事件类型 + 稳定的 subject。subject 不要用会变的标题。

每次不同 URL 都留下。这次没有新公告，不等于事件结束。只有原文写了终止、完成或撤销，才改状态。

渲染前运行：`python scripts/stock_assistant.py track-events events.json --db data/intelligence.db`
简报里的「最近三次」读这个库，加上本次公告，最多三条。不要为了凑满三条去发明旧闻。
