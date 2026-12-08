-- Shared setup for the Lua unit tests, run both by plain `lua` (5.4 or later) and inside `rex do`
-- (Rex's Lua 5.1):
--   lua tests/lua/test_<x>.lua        rex do /abs/path/tests/lua/test_<x>.lua
-- Puts agent_panel/lua on package.path, installs a stub `rex` global (no server calls), and gives
-- helpers for catching util.die and capturing warnings. Only modules whose code paths here don't
-- need a real Rex are tested this way.
local here = debug.getinfo(1, "S").source:gsub("^@", ""):match("^(.*)/[^/]*$") or "."
package.path = here .. "/../../agent_panel/lua/?.lua;" .. here .. "/?.lua;" .. package.path

local H = {}

-- The repo root, for suites that read shared fixtures (tests/fixtures/...).
H.root = here .. "/../.."

-- Under `rex do`, the real API (kept for shelling out: os.execute raises there).
local real_rex = rex

-- Rex's os.date refuses a nil format (Lua's default is "%c"); luaunit passes one.
local os_date = os.date
os.date = function(fmt, t)
  if t == nil then return os_date(fmt or "%c") end
  return os_date(fmt or "%c", t)
end

local function sh(cmd)
  if real_rex and real_rex.exec then
    local r = real_rex.exec({ "/bin/sh", "-c", cmd })
    assert(r and r.ok, cmd)
  else
    assert(os.execute(cmd))
  end
end

-- Every rex.exec call, and the canned answer for it: tests set H.exec_handler(argv, opts) -> result.
H.exec_calls = {}
H.exec_handler = function() return { ok = false, code = 1, stdout = "", stderr = "" } end

rex = {
  args = {},
  exec = function(argv, opts)
    H.exec_calls[#H.exec_calls + 1] = { argv = argv, opts = opts }
    return H.exec_handler(argv, opts)
  end,
  call = function() error("rex.call is not available in the Lua unit tests") end,
}

local util = require("agent_session.util")
H.util = util

-- Fresh launcher args for each test.
function H.reset(env)
  H.exec_calls = {}
  H.exec_handler = function() return { ok = false, code = 1, stdout = "", stderr = "" } end
  util.args = { argv = {}, cwd = "/nowhere", env = env or {} }
end

-- The message fn died with (via util.die), or nil if it returned. Other errors propagate.
function H.dies(fn)
  local ok, err = pcall(fn)
  if ok then return nil end
  local msg = util.die_message(err)
  if msg == nil then error(err, 0) end
  return msg
end

-- Run fn with stderr captured; returns what was written and the message it died with (or nil).
function H.stderr_of(fn)
  local real = io.stderr
  local buf = {}
  io.stderr = { write = function(self, ...)
    for _, s in ipairs({ ... }) do buf[#buf + 1] = tostring(s) end
    return self
  end, flush = function() end }
  local ok, msg = pcall(H.dies, fn)
  io.stderr = real
  if not ok then error(msg, 0) end
  return table.concat(buf), msg
end

-- A new empty directory (plain Lua can't make one, so this shells out).
function H.mkdir(path) sh("mkdir -p '" .. path .. "'") end

function H.tmpdir()
  local p = os.tmpname()
  os.remove(p)
  sh("mkdir -p '" .. p .. "'")
  return p
end

function H.write(path, text)
  local f = assert(io.open(path, "wb"))
  f:write(text)
  f:close()
end

function H.chmod(path, mode) sh("chmod " .. mode .. " '" .. path .. "'") end

function H.rmtree(path)
  if path:match("^/") and #path > 5 then sh("rm -rf '" .. path .. "'") end
end

return H
