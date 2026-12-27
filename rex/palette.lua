-- "rexy: Workers…" in Rex's command palette: see all workers and decide, from any connected Rex app.
--
-- It runs with the configuration, where Rex does not say which server it is. A server on a socket of
-- its own therefore needs REX_SERVER set in the program that `setup` names.
local M = {}

local function line(s) return (tostring(s or ""):gsub("%s+", " ")) end

function M.setup(bin)
  local function rexy(...)
    local r, err = rex.exec({ bin, ... }, { env = { PATH = (rex.exec.login_path() or "/usr/bin:/bin") .. ":" .. (os.getenv("REX_BIN_DIR") or "") }, timeout = 30 })
    if not r then error({ message = tostring(err) }) end
    if not r.ok then error({ message = line(r.stderr) }) end
    return r.stdout
  end

  -- The request as short rows, which no screen cuts off, or nil if it is too long to decide here.
  local function rows_of(ask)
    local rows = {}
    for part in (ask.title .. "\n" .. ask.detail .. "\n"):gmatch("(.-)\r?\n") do
      for _, l in ipairs(rex.text.wrap(line(part), 30)) do
        if l:find("%S") then rows[#rows + 1] = { id = "row" .. #rows, title = l } end
      end
    end
    return #rows <= 8 and rows or nil
  end

  local function answer(job, ask)
    local words = { "answer", job.id, ask.id, "--" }
    for _, q in ipairs(ask.questions) do
      local got
      if #q.options > 0 then
        local items = {}
        for i, o in ipairs(q.options) do items[i] = { id = tostring(i), title = o } end
        got = rex.ui.pick({ title = q.text, items = items, allow_other = true })
        got = type(got) == "table" and got.text or q.options[tonumber(got) or 0]
      else
        got = rex.ui.input({ title = q.text })
      end
      if not got or not got:find("%S") then return end
      words[#words + 1] = got
    end
    rexy(unpack(words))
  end

  rex.action({
    name = "rexy_workers",
    title = "rexy: Workers…",
    category = "rexy",
    keywords = "agent claude codex opencode pi approve",
    run = function(ctx)
      local jobs, items = {}, {}
      for _, r in ipairs(rex.json.decode(rexy("feed", "all")).jobs) do
        local j = r.job
        jobs[j.id] = j
        items[#items + 1] = { id = j.id, title = line(j.label), subtitle = line(j.asks[1] and j.asks[1].title or j.detail), detail = j.worker .. ", " .. (j.status == "blocked" and "needs you" or j.status), icon = "terminal" }
      end
      local id = rex.ui.pick({ title = "Workers", items = items })
      local job = id and jobs[id]
      if not job then return end
      local ask = job.asks[1]
      if ask and ask.kind == "question" then return answer(job, ask) end
      local rows = ask and rows_of(ask)
      local todo = rows or {}
      if rows then
        todo[#todo + 1] = { id = "approve", title = "Allow once" }
        todo[#todo + 1] = { id = "deny", title = "Decline" }
      end
      todo[#todo + 1] = { id = "show", title = ask and not rows and "Read the whole request in the terminal" or "Show terminal", icon = "terminal" }
      todo[#todo + 1] = { id = "send", title = "Send a message…" }
      todo[#todo + 1] = { id = "cancel", title = "Cancel this worker" }
      local what = rex.ui.pick({ title = line(job.label), items = todo })
      if what == "approve" or what == "deny" then rexy(what, job.id, ask.id)
      elseif what == "show" then rexy("show", job.id, "--block", ctx.block_id)
      elseif what == "send" then
        local text = rex.ui.input({ title = "Message to " .. line(job.label) })
        if text and text:find("%S") then rexy("send", job.id, "-t", text) end
      elseif what == "cancel" and rex.ui.pick({ title = "End this worker for good?", items = { { id = "no", title = "Keep it" }, { id = "yes", title = "Cancel it" } } }) == "yes" then
        rexy("cancel", job.id)
      end
    end,
  })

  rex.action({
    name = "rexy_board",
    title = "rexy: Open Board",
    category = "rexy",
    run = function(ctx) rexy("board", "--block", ctx.block_id) end,
  })
end

return M
