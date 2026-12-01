---
name: followup-desk
display_name: 档案追问台
description: 针对简报里的某一只，只用本地档案回答一句。
version: 3.0.0
---

# 档案追问台
用户看完简报再问一句时启用。不要重出整份报告。

运行：
`python scripts/stock_assistant.py answer 报告.brief.json "用户的问题" --code 证券代码`

规则：
- 原样转述命令输出。
- 问题里要能对上名称或代码。对不上就让用户点名。
- 「算不算大事」「要不要动」只回答不能判断，并重复芯片名称。
- 来源、比较、最近三次、数字冲突，都只使用 brief 里已经写好的答案。
- 档案没有的，说没有。不要上网补，不要用常识补。

HTML 里的「就这一句」是同一套答案的离线副本。对话里仍以 `answer` 命令为准。
