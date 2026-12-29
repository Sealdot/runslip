// Optional, offline check of the exact snippet shipped in the skill. Run with Node.
const assert = require("node:assert/strict")
const fs = require("node:fs")
const path = require("node:path")
const skill = path.join(__dirname, "../skills/thread-read-delta/SKILL.md")
const snippet = fs.readFileSync(skill, "utf8").split("```js\n")[1].split("\n```")[0]
const render = Function(snippet + "\nreturn threadDelta")()
const item = {id:"entry", text:"Fictional offline map. ".repeat(60)}
const turn = {id:"t1", status:"running", items:[item, {id:"obsolete"}]}
const page = {thread:{id:"atlas"}, turns:[turn], page:{hasMore:true}}
const encode = JSON.stringify
const old = encode(page)

assert.equal(render(null, old), old)
assert.deepEqual(JSON.parse(render(old, old)), {unchanged:true})
for (const raw of ["short", old.slice(0, -5), encode({...page, error:"offline"}),
                   encode({...page, thread:{id:"birch"}}), encode({...page, turns:[]}),
                   encode({...page, turns:[{...turn, items:[42]}]})]) {
  assert.equal(render(old, raw), raw)
}

const current = {
  thread: {id:"atlas"},
  turns: [{...turn, status:"failed", error:"changed", items:[{id:"new"}, item], nextItemCursor:"next"},
          {id:"t2", items:[item]}],
  page: {hasMore:false}
}
const delta = JSON.parse(render(old, encode(current))).fromPreviousItems
assert.equal(delta.turns[0].items[1], 0)
delta.turns[0].items[1] = turn.items[0]
assert.deepEqual(delta, current)

const a = {threadId:"atlas", turnId:"t1", items:[item], nextItemCursor:"first"}
const b = {...a, items:[item, {...item, text:"updated"}], nextItemCursor:"second"}
const changed = JSON.parse(render(encode(a), encode(b))).fromPreviousItems
assert.deepEqual(changed, {...b, items:[0, b.items[1]]})
console.log("Thread delta checks passed")
