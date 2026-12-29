---
name: thread-read-delta
description: 多次回读同一 Codex 对话、核对交接进度或等待回执时，用游标和逐项差异减少重复上下文。首次读、失去基线或换范围时取全量。
---

只读已获准的目标对话。问进度时先用 `read_thread` 的 `includeTurns:false`。等新进展时优先 `wait_threads`，沿用每个目标自己的 `afterCursor`。超时只说明尚未观察到更新。需要答复或证据时读相应轮次，按游标补页。看过状态不等于看过结论。

在支持 `store/load` 的工具中，在输出给模型**之前**比较。每个用户轮次、目标和接收范围使用新命名空间，每页用完整请求参数区分。只对单个成功的纯文本结果使用下方函数。第一次原样输出，并把原始字符串存入本轮临时缓存。下次用上次完整字符串作 `prev`，本次字符串作 `raw`，输出函数返回值，缓存替换为本次原串。错误、压缩上下文、上一页没读全、换人或改变用途时清空基线。无可用缓存就按游标读取。

```js
function threadDelta(prev, raw) {
  if (!prev || !raw) return raw
  if (prev === raw) return '{"unchanged":true}'
  try {
    const a = JSON.parse(prev), b = JSON.parse(raw)
    const id = x => x.thread?.id ?? x.threadId
    if (!id(a) || id(a) !== id(b) || a.error || b.error ||
        JSON.stringify(a) !== prev || JSON.stringify(b) !== raw) return raw
    const turns = x => x.turns ?? [{id:x.turnId, items:x.items}]
    const old = turns(a), next = turns(b)
    if (!Array.isArray(old) || !Array.isArray(next) ||
        old.some(t => !t.id) || new Set(old.map(t => t.id)).size !== old.length) return raw
    for (const t of next) {
      if (!Array.isArray(t.items) || t.items.some(x => !x || typeof x !== 'object')) return raw
      const base = old.find(u => u.id === t.id)
      if (!base) continue
      const refs = new Map(base.items.map((x,i) => [JSON.stringify(x), i]))
      t.items.forEach((x,i) => { t.items[i] = refs.get(JSON.stringify(x)) ?? x })
    }
    const s = JSON.stringify({fromPreviousItems:b})
    return s.length + 64 < raw.length ? s : raw
  } catch { return raw }
}
```

`unchanged` 只表示本次返回完全相同。`fromPreviousItems` 下仍是当前页的完整顺序，items 里的整数指向上一版同轮 items 的零起始位置。未列出的旧条目已离开本页。保留状态、错误和分页字段。要引用原话、排除截断、核验签收或发现序号对不上，直接查当前完整缓存或重读原件。缺失回执不得触发重复派发。结束时清理临时缓存，不将对话正文写入项目。
