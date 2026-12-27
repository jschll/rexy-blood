-- Runs the palette command with prepared answers in place of a person: `rex do test/palette.lua`.
-- It reads { palette, bin, block, answers } from $HOME/palette.json and prints what was offered.
local file = assert(io.open(os.getenv("PALETTE_TEST")))
local given = rex.json.decode(file:read("*a"))
file:close()
local run, offered = nil, {}
local function reply(kind)
  return function(p)
    local seen = { kind = kind, title = p.title, items = {} }
    for i, item in ipairs(p.items or {}) do seen.items[i] = item.id .. ": " .. item.title end
    offered[#offered + 1] = seen
    local answer = table.remove(given.answers, 1)
    if answer == "first" then return p.items[1].id end
    return answer
  end
end
local fake = setmetatable({
  action = function(a) if a.name == "rexy_workers" then run = a.run end end,
  ui = { pick = reply("pick"), input = reply("input") },
}, { __index = rex })
local source = assert(loadfile(given.palette))
setfenv(source, setmetatable({ rex = fake }, { __index = _G }))
source().setup(given.bin)
run({ block_id = given.block })
print(rex.json.encode({ offered = offered, left = #given.answers }))
