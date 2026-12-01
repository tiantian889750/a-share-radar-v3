---
name: relation-intelligence
display_name: 名单关联
description: 只把来源点名的公司关系挂到名单证券上，不推断产业链。
version: 3.0.0
---

# 名单关联
只使用带 URL、且 `verified: true` 的关系记录。关系类型可以是客户、供应商、参股、合作，但必须是原文写明的。

用证券代码和名单求交。对不上就不写。不要用行业相近、概念或常识去补关系。
不要把关系写成业绩影响或股价影响。

挂上名单之后，如果它相对上一份是新的，芯片可以是「关联披露」；如果已有更优先的公告或财报，关联只出现在点开后的事实里。
`python scripts/stock_assistant.py analyze-relations relations.json config/watchlist.csv`
