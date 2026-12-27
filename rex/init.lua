-- The rexy board, a native Rex block: every worker on one line, and one worker in full.
--
-- `rexy board` creates it with { bin, home, parent }. It asks `rexy feed` for what to show and runs
-- the same `rexy` commands as a person would. It never decides anything by itself.
local Board = rex.block_type({
  name = "dev.rexy.board",
  title = "rexy workers",
  description = "The workers that rexy started from one pane, or all of them.",
})

local function ink(fields) return rex.tui.style(fields) end
local plain = ink({})
local bold, dim, picked = ink({ bold = true }), ink({ dim = true }), ink({ reverse = true })
local tone = {
  blocked = ink({ fg = "yellow", bold = true }), failed = ink({ fg = "red" }), limited = ink({ fg = "red" }),
  interrupted = ink({ fg = "red" }), working = ink({ fg = "blue" }), starting = ink({ fg = "blue" }), done = ink({ fg = "green" }),
}
local word = { blocked = "needs you", limited = "usage limit" }

-- Worker text can hold anything. Rex draws it cell by cell, and tabs and line ends become spaces.
local function line(s) return (tostring(s or ""):gsub("%s+", " ")) end

local function age(ms)
  local s = math.max(0, os.time() - math.floor(ms / 1000))
  if s < 60 then return s .. "s" elseif s < 3600 then return math.floor(s / 60) .. "m" elseif s < 86400 then return math.floor(s / 3600) .. "h" end
  return math.floor(s / 86400) .. "d"
end

local function rexy(b, ...)
  local o = b.options
  local env = { PATH = (rex.exec.login_path() or "/usr/bin:/bin") .. ":" .. (os.getenv("REX_BIN_DIR") or "") }
  if o.home and o.home ~= "" then env.REXY_HOME = o.home end
  local r, err = rex.exec({ o.bin or "rexy", ... }, { env = env, timeout = 30 })
  if not r then return nil, tostring(err) end
  if not r.ok then return nil, line(r.stderr ~= "" and r.stderr or ("rexy ended with " .. r.code)):gsub("^rexy: ", "") .. "" end
  return r.stdout
end

local function current(b)
  for i, row in ipairs(b.cache.rows or {}) do
    if row.job.id == b.state.job then return row, i end
  end
  local first = (b.cache.rows or {})[1]
  return first, first and 1 or 0
end

local function load(b)
  if b.cache.busy then return end
  b.cache.busy = true
  local row = b.state.open and current(b)
  local out, err = rexy(b, "feed", (b.options.parent or "") ~= "" and b.options.parent or "all", row and row.job.id or nil)
  b.cache.busy = false
  local v = out and rex.json.decode(out)
  if not v then b.cache.note = err or "rexy gave no list"; return end
  b.cache.rows, b.cache.log = v.jobs, v.log
end

function Board:create()
  self:every(1, function(b) load(b) end)
end

local function say(b, text) b.cache.note = text end

-- Runs a command for the open worker and shows what went wrong, if anything.
local function act(b, ...)
  say(b, "Sending…")
  local out, err = rexy(b, ...)
  say(b, not out and err or nil)
  load(b)
end

local function lines_of(b, row, width)
  local out = {}
  local function add(text, style)
    for part in (tostring(text or "") .. "\n"):gmatch("(.-)\r?\n") do
      for _, l in ipairs(rex.text.wrap(part:gsub("\t", "  "), width)) do out[#out + 1] = { l, style or plain } end
    end
  end
  local ask = row.job.asks[1]
  if not ask then
    add(b.cache.log, dim)
  else
    -- Alone, so that nothing a worker wrote before can pass for a part of its request.
    add(ask.title, bold)
    if ask.detail ~= "" then add(ask.detail) end
    for _, q in ipairs(ask.questions) do
      add(q.text, bold)
      for i, o in ipairs(q.options) do add("  " .. i .. "  " .. o) end
    end
  end
  return out
end

local function roster(b, f)
  local rows = b.cache.rows or {}
  if #rows == 0 then f:print(2, 3, dim(b.cache.rows and "No workers yet" or "Loading…")); return end
  local _, at = current(b)
  local page = math.max(1, math.floor((f.height - 4) / 2))
  local first = math.max(1, math.min(at - math.floor(page / 2), #rows - page + 1))
  for n = 0, page - 1 do
    local row = rows[first + n]
    if not row then break end
    local j, y = row.job, 3 + n * 2
    local state = word[j.status] or j.status
    local side = state .. "  " .. age(row.started_ms)
    local name = rex.text.truncate(line(j.label) .. "  " .. line(j.worker), math.max(4, f.width - #side - 5))
    if first + n == at then f:print(1, y, picked(rex.text.pad(" " .. name, math.max(1, f.width - #side - 3)))) else f:print(2, y, bold(name)) end
    f:print(math.max(1, f.width - #side), y, (tone[j.status] or dim)(side))
    local ask = j.asks[1]
    local more = #j.asks > 1 and ("1 of " .. #j.asks .. " requests: ") or ""
    f:print(4, y + 1, dim(rex.text.truncate(more .. line(ask and ask.title or j.detail ~= "" and j.detail or j.model), math.max(1, f.width - 5))))
  end
end

local function detail(b, f, row)
  local j = row.job
  local state = (word[j.status] or j.status) .. (#j.asks > 1 and (", request 1 of " .. #j.asks) or "")
  f:print(2, 3, (tone[j.status] or dim)(state), dim(rex.text.truncate("  " .. line(j.worker) .. "  " .. line(j.model) .. "  turn " .. j.turn .. "  " .. line(j.branch), math.max(1, f.width - #state - 4))))
  local all = lines_of(b, row, math.max(10, f.width - 3))
  local page = math.max(1, f.height - 6)
  local last = math.max(0, #all - page)
  local ask = j.asks[1]
  local id = ask and (j.id .. " " .. ask.id) or ""
  if b.cache.shown ~= id then
    -- A new request starts at its first line and counts as read only once its last line was drawn.
    b.cache.shown, b.cache.since, b.cache.read = id, rex.time.monotonic(), false
    b.cache.top = ask and 0 or nil
  end
  local top = b.cache.top and math.max(0, math.min(b.cache.top, last)) or last
  for i = 1, page do
    local l = all[top + i]
    if l then f:print(2, 4 + i, l[2](l[1])) end
  end
  if ask and top + page >= #all then b.cache.read = true end
  b.cache.last, b.cache.page, b.cache.at = last, page, top
end

function Board:draw(f)
  if f.width < 24 or f.height < 8 then f:print(1, 1, "Too small"); return end
  local row = current(self)
  local opened = self.state.open and row
  local waiting = 0
  for _, r in ipairs(self.cache.rows or {}) do if r.job.status == "blocked" then waiting = waiting + 1 end end
  f:print(2, 1, bold(opened and rex.text.truncate(line(row.job.label), f.width - 3) or "Workers"), opened and "" or dim("  " .. #(self.cache.rows or {}) .. (waiting > 0 and (", " .. waiting .. " need you") or "")))
  if opened then detail(self, f, row) else roster(self, f) end
  if self.cache.note then f:print(2, f.height - 1, tone.failed(rex.text.truncate(line(self.cache.note), f.width - 3))) end
  local hints
  if opened then
    local ask = row.job.asks[1]
    hints = { { key = "esc", label = "back" } }
    if ask and not self.cache.read then hints[#hints + 1] = { key = "↓", label = "read on" }
    elseif ask and ask.kind == "permission" then hints[#hints + 1] = { key = "y", label = "allow once" }; hints[#hints + 1] = { key = "n", label = "decline" }
    elseif ask then hints[#hints + 1] = { key = "r", label = "answer" } end
    for _, h in ipairs({ { key = "m", label = "message" }, { key = "t", label = "terminal" }, { key = "x", label = "cancel" } }) do hints[#hints + 1] = h end
  else
    hints = { { key = "↑↓", label = "choose" }, { key = "enter", label = "open" } }
  end
  local _, foot = f:cut_bottom(1)
  foot:hints(hints)
end

local function move(b, n)
  say(b, nil)
  if b.state.open then b.cache.top = math.max(0, math.min(b.cache.last or 0, (b.cache.top or b.cache.last or 0) + n)); return end
  local _, at = current(b)
  local row = (b.cache.rows or {})[at + n]
  if row then b.state.job = row.job.id end
end

-- The open worker's request, if the person has had it in full on the screen. What they decide on is
-- what was drawn, so a request that has just replaced another one is refused.
local function asked(b, kind)
  local row = b.state.open and current(b)
  local ask = row and row.job.asks[1]
  if not ask or ask.kind ~= kind then return end
  if b.cache.shown ~= row.job.id .. " " .. ask.id or rex.time.monotonic() - b.cache.since < 0.7 then say(b, "This request is new. Read it, then press again"); return end
  if not b.cache.read then say(b, "Scroll down to the end of the request first"); return end
  return row.job, ask
end

local function answer(b)
  local job, ask = asked(b, "question")
  if not job then return end
  local words = { "answer", job.id, ask.id, "--" }
  for _, q in ipairs(ask.questions) do
    local text = b:input({ title = rex.text.truncate(line(q.text), 60) .. (#q.options > 0 and " (number or text)" or "") })
    if not text or not text:find("%S") then say(b, "Nothing sent"); return end
    words[#words + 1] = q.options[tonumber(text) or 0] or text
  end
  act(b, unpack(words))
end

local keys = Board.keys
function keys:down() move(self, 1) end
function keys:up() move(self, -1) end
keys.j, keys.k = keys.down, keys.up
function keys:pagedown() move(self, self.state.open and (self.cache.page or 1) or 5) end
function keys:pageup() move(self, -(self.state.open and (self.cache.page or 1) or 5)) end
function keys:enter()
  local row = current(self)
  if not row or self.state.open then return end
  self.state.job, self.state.open = row.job.id, true
  self.cache.top, self.cache.shown, self.cache.log = nil, nil, ""
  say(self, nil)
  load(self)
end
function keys:escape() self.state.open = false; self.cache.top = nil; say(self, nil) end
function keys:y()
  local job, ask = asked(self, "permission")
  if job then act(self, "approve", job.id, ask.id) end
end
function keys:n()
  local job, ask = asked(self, "permission")
  if job then act(self, "deny", job.id, ask.id) end
end
function keys:r() answer(self) end
function keys:m()
  local row = self.state.open and current(self)
  if not row then return end
  local text = self:input({ title = "Message to " .. rex.text.truncate(line(row.job.label), 40) })
  if not text or not text:find("%S") then return end
  local live = ({ starting = true, working = true, blocked = true })[row.job.status]
  -- A finished worker may be open or closed. Only rexy knows, so the closed case is tried second.
  say(self, "Sending…")
  local out, err = rexy(self, "send", row.job.id, "-t", text)
  if not out and not live then out, err = rexy(self, "resume", row.job.id, "-t", text, "--block", (self.options.parent or "") ~= "" and self.options.parent or self.id) end
  say(self, not out and err or nil)
  load(self)
end
function keys:t()
  local row = self.state.open and current(self)
  if not row or row.block == "" then say(self, "No terminal is open for this worker"); return end
  local list = rex.session.list_blocks({})
  for _, block in ipairs(list and list.blocks or {}) do
    if (block.block_id or block.id) == row.block then
      act(self, block.placement == "detached" and "show" or "hide", row.job.id, "--block", self.id)
      return
    end
  end
  say(self, "This worker's terminal is closed or in another session")
end
function keys:x()
  local row = self.state.open and current(self)
  if not row then return end
  local text = self:input({ title = "Type cancel to end this worker for good" })
  if text == "cancel" then act(self, "cancel", row.job.id) end
end
Board.repeats = { "down", "up", "j", "k" }

Board.methods.jobs = {
  description = "The workers on the board and which one is selected.",
  run = function(b)
    local out = {}
    for _, r in ipairs(b.cache.rows or {}) do out[#out + 1] = { id = r.job.id, label = r.job.label, status = r.job.status } end
    local row = current(b)
    return { jobs = rex.json.array(out), selected = row and row.job.id or "", open = b.state.open == true, note = b.cache.note or "" }
  end,
}
