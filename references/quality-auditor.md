---
name: quality-auditor
display_name: 可信度审计
description: 统计采集、核实、缺失、冲突，并挡住未核验数据。
version: 3.0.0
---

# 可信度审计
每份简报在三行变化下面给出四个数：采集、核实、缺失、冲突。
未核验、日期不对、链接打不开，都计入缺失，正文写「未取得」。不要估一个数填上。

同一 `fact_key` 有不同值：标记「来源冲突待核实」，两边都留，不挑正确的那个。
只有一个来源：写「仅单一来源，无法交叉核验」。

`python scripts/stock_assistant.py check-consistency consistency.json`
重大公告仍然必须回到官方原文。
