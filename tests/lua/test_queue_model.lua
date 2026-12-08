-- queue_model.lua: the queue's pure model (ids, whole-token linking, order, suggestions, derived state).
-- The commands that store and print it are tested through the launcher (tests/test_queue*.py).
local here = debug.getinfo(1, "S").source:gsub("^@", ""):match("^(.*)/[^/]*$") or "."
package.path = here .. "/?.lua;" .. package.path
local H = require("helper")
local lu = require("luaunit")
local M = require("agent_session.queue_model")
local config = require("agent_session.config")
local unpack = table.unpack or unpack

local HOUR, DAY = 3600, 86400

-- A queue whose items have these ids in order, title "Title <id>", and the fields in over[id].
local function queue(ids, over)
  local q = M.new()
  for i, id in ipairs(ids) do
    local item = { key = id, id = id, title = "Title " .. id, order = i, after = {}, done = false, deployed = false,
                   created_at = 0 }
    for k, v in pairs((over or {})[id] or {}) do item[k] = v end
    q.items[#q.items + 1] = item
  end
  return q
end

local function orders(q)
  local out = {}
  for _, i in ipairs(q.items) do out[i.id] = i.order end
  return out
end

local function states(items)
  local out = {}
  for _, i in ipairs(items) do out[i.id] = i.state end
  return out
end

local function no_facts(extra)
  local f = { merged = {}, deployed = {}, open = {}, worktree = {}, rex = {} }
  for k, v in pairs(extra or {}) do f[k] = v end
  return f
end

TestIds = {}
function TestIds:setUp() H.reset() end
function TestIds:test_key_titles_become_lowercase_keys()
  lu.assertEquals(M.derive_id("DEF-127 : Login loop", {}), "def-127")
  lu.assertEquals(M.derive_id("Fix the  Login!! page", {}), "fix-the-login-page")
  lu.assertEquals(M.derive_id(":", {}), "item")
end
-- Real board titles (sampled 2026-12-08) read "KEY-n — Title": a space, an em dash, a space. The key is the id; the
-- title is kept whole.
local EM = "\226\128\148"
function TestIds:test_em_dash_titles_give_the_key()
  lu.assertEquals(M.derive_id("FEAT-23 " .. EM .. " Sample feature", {}), "feat-23")
  lu.assertEquals(M.derive_id("DEF-41" .. EM .. "Sample defect", {}), "def-41")
  local items = M.from_source({ { key = "PVTI_test_1", title = "FEAT-23 " .. EM .. " Sample feature" } }, {}, {}, 100)
  lu.assertEquals({ items[1].id, items[1].title }, { "feat-23", "FEAT-23 " .. EM .. " Sample feature" })
  local q = M.new()
  M.add(q, { title = "DEF-41 " .. EM .. " Sample defect" }, 100)
  lu.assertEquals({ q.items[1].id, q.items[1].title }, { "def-41", "DEF-41 " .. EM .. " Sample defect" })
end
function TestIds:test_derive_id_makes_duplicates_unique()
  lu.assertEquals(M.derive_id("Same title", { ["same-title"] = true, ["same-title-2"] = true }), "same-title-3")
  lu.assertEquals(M.derive_id("FEAT-5 : x", { ["feat-5"] = true }), "feat-5-2")
end
function TestIds:test_long_titles_are_cut_to_thirty_bytes_without_a_trailing_dash()
  local id = M.derive_id("An extremely long title that goes on and on", {})
  lu.assertEquals(id, "an-extremely-long-title-that-g")
  lu.assertEquals(M.derive_id("abcdefghijklmnopqrstuvwxyz abc d", {}), "abcdefghijklmnopqrstuvwxyz-abc")
  lu.assertEquals(M.derive_id("abcdefghijklmnopqrstuvwxyzabc d", {}), "abcdefghijklmnopqrstuvwxyzabc")
end
function TestIds:test_a_key_needs_a_boundary_and_is_capped()
  lu.assertEquals(M.derive_id("Re-2fa setup", {}), "re-2fa-setup")
  lu.assertEquals(M.derive_id("DEF-127-foo", {}), "def-127")
  lu.assertEquals(M.derive_id("FEAT-23", {}), "feat-23")
  lu.assertEquals(M.derive_id(string.rep("a", 40) .. "-1 : x", {}), string.rep("a", 30))
end
function TestIds:test_valid_ids()
  lu.assertTrue(M.valid_id("feat-23")); lu.assertTrue(M.valid_id("#23")); lu.assertTrue(M.valid_id("a"))
  lu.assertFalse(M.valid_id("Bad Id")); lu.assertFalse(M.valid_id("-x")); lu.assertFalse(M.valid_id("#x"))
  lu.assertFalse(M.valid_id(""))
end

TestFind = {}
function TestFind:test_find_gives_item_and_index_or_dies()
  local q = queue({ "a", "b" })
  local item, i = M.find(q, "b")
  lu.assertEquals({ item.id, i }, { "b", 2 })
  lu.assertEquals(H.dies(function() M.find(q, "zz") end), "no queue item 'zz'")
end

TestAdd = {}
function TestAdd:test_add_appends_with_a_derived_id()
  local q = queue({ "a" })
  local item = M.add(q, { title = "FEAT-255 : Queue panel" }, 100)
  lu.assertEquals({ item.id, item.key, item.order, item.title, item.created_at, item.done, item.deployed },
                  { "feat-255", "feat-255", 2, "FEAT-255 : Queue panel", 100, false, false })
  lu.assertEquals(item.after, {})
end
function TestAdd:test_at_inserts_and_renumbers()
  local q = queue({ "a", "b", "c" }); M.add(q, { title = "New", id = "n", at = 2 }, 100)
  lu.assertEquals(orders(q), { a = 1, n = 2, b = 3, c = 4 })
end
function TestAdd:test_at_is_clamped()
  local q = queue({ "a", "b" }); M.add(q, { title = "Low", id = "lo", at = 0 }, 1); M.add(q, { title = "High", id = "hi", at = 99 }, 1)
  lu.assertEquals(orders(q), { lo = 1, a = 2, b = 3, hi = 4 })
end
function TestAdd:test_agent_and_after_are_kept()
  local q = queue({ "a" }); local item = M.add(q, { title = "T", id = "t", agent = "a1", after = { "a" } }, 1)
  lu.assertEquals({ item.agent, item.after }, { "a1", { "a" } })
end
function TestAdd:test_refusals()
  local q = queue({ "a" })
  lu.assertEquals(H.dies(function() M.add(q, { title = "x", id = "a" }, 1) end), "queue item 'a' already exists")
  lu.assertEquals(H.dies(function() M.add(q, { title = "x", id = "Bad Id" }, 1) end),
                  "id must be lowercase letters, digits and dashes: 'Bad Id'")
  lu.assertEquals(H.dies(function() M.add(q, { title = "x", after = { "zz" } }, 1) end), "no queue item 'zz'")
  lu.assertEquals(H.dies(function() M.add(q, { title = "  " }, 1) end), "a queue item needs a title")
  lu.assertEquals(H.dies(function() M.add(q, { title = "x", agent = "Not An Agent" }, 1) end),
                  "not an agent name: 'Not An Agent'")
  lu.assertEquals(#q.items, 1)
end

TestOrder = {}
function TestOrder:test_a_bad_position_is_refused()
  local q = queue({ "a", "b" })
  for _, n in ipairs({ "two", "", "1.5" }) do
    lu.assertEquals(H.dies(function() M.order(q, "a", n) end), "position must be a whole number: '" .. n .. "'")
    lu.assertEquals(H.dies(function() M.add(q, { title = "x", at = n }, 1) end), "position must be a whole number: '" .. n .. "'")
  end
  lu.assertEquals(H.dies(function() M.order(q, "a", nil) end), "position must be a whole number: 'nil'")
  lu.assertEquals(orders(q), { a = 1, b = 2 })
  M.order(q, "a", "2"); lu.assertEquals(orders(q), { b = 1, a = 2 })
end
function TestOrder:test_order_moves_and_clamps()
  local q = queue({ "a", "b", "c" })
  M.order(q, "c", 1); lu.assertEquals(orders(q), { c = 1, a = 2, b = 3 })
  M.order(q, "c", 50); lu.assertEquals(orders(q), { a = 1, b = 2, c = 3 })
  lu.assertEquals(H.dies(function() M.order(q, "zz", 1) end), "no queue item 'zz'")
end

TestLink = {}
function TestLink:test_link_sets_the_agent()
  local q = queue({ "a" }); M.link(q, "a", "a1")
  lu.assertEquals(M.find(q, "a").agent, "a1")
  lu.assertEquals(H.dies(function() M.link(q, "a", "A B") end), "not an agent name: 'A B'")
  lu.assertEquals(H.dies(function() M.link(q, "a", string.rep("x", 42)) end), "not an agent name: '" .. string.rep("x", 42) .. "'")
end

TestAfter = {}
function TestAfter:test_after_adds_once()
  local q = queue({ "a", "b" }); M.after(q, "b", "a"); M.after(q, "b", "a")
  lu.assertEquals(M.find(q, "b").after, { "a" })
end
function TestAfter:test_cycles_are_refused()
  local q = queue({ "a", "b" }); M.after(q, "a", "b")
  lu.assertEquals(H.dies(function() M.after(q, "b", "a") end), "a and b would wait on each other")
  lu.assertEquals(H.dies(function() M.after(q, "a", "a") end), "an item can't wait on itself")
  lu.assertEquals(H.dies(function() M.after(q, "a", "zz") end), "no queue item 'zz'")
end
function TestAfter:test_longer_cycles_are_refused()
  local q = queue({ "a", "b", "c" }); M.after(q, "a", "b"); M.after(q, "b", "c")
  lu.assertEquals(H.dies(function() M.after(q, "c", "a") end), "a and c would wait on each other")
end

TestDone = {}
function TestDone:test_done_marks_and_times()
  local q = queue({ "a", "b" })
  M.done(q, "a", false, 50); M.done(q, "b", true, 60)
  local a, b = M.find(q, "a"), M.find(q, "b")
  lu.assertEquals({ a.done, a.deployed, a.done_at, b.done, b.deployed, b.done_at }, { true, false, 50, true, true, 60 })
end

TestRm = {}
function TestRm:test_rm_renumbers_and_clears_after()
  local q = queue({ "a", "b", "c" }); M.after(q, "c", "a"); M.rm(q, "a")
  lu.assertEquals(orders(q), { b = 1, c = 2 }); lu.assertEquals(M.find(q, "c").after, {})
  lu.assertEquals(H.dies(function() M.rm(q, "a") end), "no queue item 'a'")
end

TestSuggest = {}
function TestSuggest:test_sids_count_up_from_the_highest()
  local s = { version = 1, suggestions = { { sid = "s4", op = "done", id = "x" } } }
  lu.assertEquals(M.suggest(s, "done", { id = "y" }, 1), "s5")
  lu.assertEquals(M.suggest({ version = 1, suggestions = {} }, "done", { id = "y" }, 1), "s1")
end
function TestSuggest:test_sids_are_never_reused()
  local s = { version = 1, suggestions = {} }
  local q = queue({ "a" })
  local s1 = M.suggest(s, "done", { id = "a" }, 1)
  M.reject(s, s1)
  lu.assertEquals(M.suggest(s, "done", { id = "a" }, 1), "s2")
  lu.assertEquals(s.next_sid, 3)
  lu.assertStrContains(M.encode_suggestions(s), '"next_sid":3')
end
function TestSuggest:test_each_op_needs_its_fields()
  local s = { version = 1, suggestions = {} }
  for _, c in ipairs({ { "add", {}, "suggest add: needs a title" }, { "order", { id = "a" }, "suggest order: needs a position" },
                       { "order", { id = "a", order = "x" }, "position must be a whole number: 'x'" },
                       { "link", { id = "a" }, "suggest link: needs an agent" },
                       { "link", { id = "a", agent = "A B" }, "not an agent name: 'A B'" },
                       { "after", { id = "a" }, "suggest after: needs another item" },
                       { "done", {}, "suggest done: needs an item" },
                       { "done", { id = "Bad Id" }, "id must be lowercase letters, digits and dashes: 'Bad Id'" } }) do
    lu.assertEquals(H.dies(function() M.suggest(s, c[1], c[2], 1) end), c[3], c[1])
  end
  lu.assertEquals(s.suggestions, {})
end
function TestSuggest:test_suggestion_text_never_raises()
  for _, op in ipairs({ "add", "order", "link", "after", "done" }) do
    lu.assertIsString(M.suggestion_text({ op = op }))
  end
end
function TestSuggest:test_unknown_op_is_refused()
  lu.assertEquals(H.dies(function() M.suggest({ version = 1, suggestions = {} }, "merge", {}, 1) end),
                  "unknown suggestion 'merge'")
end
function TestSuggest:test_apply_revalidates_and_always_drops()
  local q, s = queue({ "a" }), { version = 1, suggestions = {} }
  local sid = M.suggest(s, "link", { id = "def-128", agent = "a1" }, 1)
  lu.assertEquals(sid, "s1")
  lu.assertEquals(H.dies(function() M.apply(q, s, sid, nil) end), "item def-128 no longer exists")
  lu.assertEquals(#s.suggestions, 0)
end
function TestSuggest:test_apply_runs_each_op()
  local q, s = queue({ "a", "b" }), { version = 1, suggestions = {} }
  local s1 = M.suggest(s, "add", { title = "Two", id = "two", at = 1 }, 1)
  local s2 = M.suggest(s, "order", { id = "a", order = 3 }, 1)
  local s3 = M.suggest(s, "link", { id = "a", agent = "a1" }, 1)
  local s4 = M.suggest(s, "after", { id = "a", other = "b" }, 1)
  local s5 = M.suggest(s, "done", { id = "b", deployed = true }, 1)
  lu.assertEquals(M.apply(q, s, s1, nil, 7), 'Applied s1: add "Two"')
  lu.assertEquals(M.apply(q, s, s2, nil, 7), "Applied s2: order a 3")
  lu.assertEquals(M.apply(q, s, s3, nil, 7), "Applied s3: link a a1")
  lu.assertEquals(M.apply(q, s, s4, nil, 7), "Applied s4: after a b")
  lu.assertEquals(M.apply(q, s, s5, nil, 7), "Applied s5: done b --deployed")
  lu.assertEquals(orders(q), { two = 1, b = 2, a = 3 })
  local a, b = M.find(q, "a"), M.find(q, "b")
  lu.assertEquals({ a.agent, a.after, b.done, b.deployed, b.done_at }, { "a1", { "b" }, true, true, 7 })
  lu.assertEquals(s.suggestions, {})
end
function TestSuggest:test_order_op_with_a_source_only_says_where()
  local q, s = queue({ "a" }), { version = 1, suggestions = {} }
  local sid = M.suggest(s, "order", { id = "a", order = 1 }, 1)
  lu.assertEquals(M.apply(q, s, sid, "gh-project acme/7"), "move Title a in gh-project acme/7")
  lu.assertEquals(#s.suggestions, 0)
end
function TestSuggest:test_a_roadmap_source_names_the_id_and_refuses_what_the_file_owns()
  local q, s = queue({ "feat-27" }), { version = 1, suggestions = {} }
  local roadmap = { type = "roadmap-file", name = "ROADMAP.md" }
  local sid = M.suggest(s, "order", { id = "feat-27", order = 1 }, 1)
  lu.assertEquals(M.apply(q, s, sid, roadmap), "move feat-27 in ROADMAP.md")
  sid = M.suggest(s, "after", { id = "feat-27", other = "feat-27" }, 1)
  lu.assertEquals(H.dies(function() M.apply(q, s, sid, roadmap) end), "this repo's order comes from ROADMAP.md; change it there")
  sid = M.suggest(s, "done", { id = "feat-27" }, 1)
  lu.assertEquals(H.dies(function() M.apply(q, s, sid, roadmap) end), "mark it done in ROADMAP.md")
  sid = M.suggest(s, "link", { id = "feat-27", agent = "a1" }, 1)
  lu.assertEquals(M.apply(q, s, sid, roadmap), "Applied s4: link feat-27 a1")   -- sids are never reused
  lu.assertEquals(s.suggestions, {})
end
function TestSuggest:test_refusals_with_a_source_from_the_config()
  local function source(line)
    local path = os.tmpname(); H.write(path, "QUEUE_SOURCE=" .. line .. "\n")
    local cfg = {}; config.parse(cfg, path); os.remove(path)
    return cfg.queue_source
  end
  local q, s = queue({ "feat-27" }), { version = 1, suggestions = {} }
  local gh, roadmap = source("gh-project acme/7 List=Focus"), source("roadmap-file ROADMAP.md")
  local sid = M.suggest(s, "add", { title = "X" }, 1)
  lu.assertEquals(H.dies(function() M.apply(q, s, sid, gh) end), "this repo's order comes from gh-project acme/7; change it there")
  sid = M.suggest(s, "order", { id = "feat-27", order = 1 }, 1)
  lu.assertEquals(M.apply(q, s, sid, gh), "move Title feat-27 in gh-project acme/7")
  sid = M.suggest(s, "order", { id = "feat-27", order = 1 }, 1)
  lu.assertEquals(M.apply(q, s, sid, roadmap), "move feat-27 in ROADMAP.md")
  sid = M.suggest(s, "done", { id = "feat-27" }, 1)
  lu.assertEquals(H.dies(function() M.apply(q, s, sid, roadmap) end), "mark it done in ROADMAP.md")
end
function TestSuggest:test_add_with_a_source_is_refused()
  local q, s = queue({ "a" }), { version = 1, suggestions = {} }
  local sid = M.suggest(s, "add", { title = "X" }, 1)
  lu.assertEquals(H.dies(function() M.apply(q, s, sid, "gh-project acme/7") end),
                  "this repo's order comes from gh-project acme/7; change it there")
end
function TestSuggest:test_reject()
  local s = { version = 1, suggestions = {} }
  local sid = M.suggest(s, "done", { id = "a" }, 1)
  M.reject(s, sid); lu.assertEquals(s.suggestions, {})
  lu.assertEquals(H.dies(function() M.reject(s, "s9") end), "no suggestion 's9'")
  lu.assertEquals(H.dies(function() M.apply(queue({}), s, "s9") end), "no suggestion 's9'")
end
function TestSuggest:test_suggestion_text()
  lu.assertEquals(M.suggestion_text({ op = "add", title = "T" }), 'add "T"')
  lu.assertEquals(M.suggestion_text({ op = "order", id = "x", order = 2 }), "order x 2")
  lu.assertEquals(M.suggestion_text({ op = "link", id = "x", agent = "a1" }), "link x a1")
  lu.assertEquals(M.suggestion_text({ op = "after", id = "x", other = "y" }), "after x y")
  lu.assertEquals(M.suggestion_text({ op = "done", id = "x" }), "done x")
end

TestLinks = {}
function TestLinks:test_the_design_table()
  for _, row in ipairs({
    { "feat-23", "feat-23-csv-export", true }, { "feat-23", "feat-23", true }, { "def-109", "x-def-109", true },
    { "#23", "feat-23-csv-export", true }, { "#2", "feat-23", false }, { "feat-23", "feat-230-bulk", false },
    { "feat-23", "myfeat-23", false }, { "feat-5", "feat-005-fix", false },
    { "csv-export", "csv-export", true }, { "csv-export", "csv-export-2", false },
  }) do
    lu.assertEquals(M.links(row[1], row[2]), row[3], row[1] .. " " .. row[2])
  end
end
function TestLinks:test_ids_compare_lowercased()
  lu.assertTrue(M.links("FEAT-23", "feat-23-x"))
  lu.assertFalse(M.links("feat-23", "feat--23"))
end
function TestLinks:test_tickets_from_the_shared_cases()
  -- one line per case in tests/fixtures/ticket-tokens.txt: "<name> <token> <token> ..." or "<name> -";
  -- tests/test_labels.py reads the same file for labels.TICKET
  local f = assert(io.open(H.root .. "/tests/fixtures/ticket-tokens.txt", "rb"))
  local text = f:read("*a"); f:close()
  local n = 0
  for line in text:gmatch("[^\n]+") do
    local name, rest = line:match("^(%S+)%s+(.+)$")
    local want = {}
    if rest ~= "-" then for t in rest:gmatch("%S+") do want[#want + 1] = t end end
    lu.assertEquals(M.tickets(name), want, name)
    n = n + 1
  end
  lu.assertTrue(n >= 10)
end

TestAutoLink = {}
function TestAutoLink:test_one_match_links_two_match_none_explicit_wins()
  local items = queue({ "feat-23", "def-41", "#7" }, { ["#7"] = { agent = "mine" } }).items
  items = M.auto_link(items, { { name = "feat-23-csv" }, { name = "def-41-a" }, { name = "def-41-b" }, { name = "x-7" } })
  lu.assertEquals({ items[1].agent, items[2].agent, items[3].agent }, { "feat-23-csv", nil, "mine" })
  lu.assertEquals(items[2].matches, { "def-41-a", "def-41-b" })
  lu.assertEquals(items[1].matches, {}); lu.assertEquals(items[3].matches, {})
end
function TestAutoLink:test_derived_values_never_reach_the_stored_queue()
  local q = queue({ "feat-23", "b" }, { b = { agent = "b1", merged_sha = "s" } })
  local before = M.encode(q)
  local items = M.auto_link(q.items, { { name = "feat-23-x" } })
  items = M.derive(items, no_facts({ deployed = { b = true } }), 0)
  lu.assertEquals({ items[1].agent, items[1].auto_linked, items[2].deployed }, { "feat-23-x", true, true })
  lu.assertEquals(M.encode(q), before)
  lu.assertNil(q.items[1].agent); lu.assertFalse(q.items[2].deployed); lu.assertNil(q.items[1].state)
end
function TestAutoLink:test_one_agent_may_link_several_items()
  local items = queue({ "feat-23", "def-41" }).items
  items = M.auto_link(items, { { name = "feat-23-def-41-fix" } })
  lu.assertEquals({ items[1].agent, items[2].agent }, { "feat-23-def-41-fix", "feat-23-def-41-fix" })
end

TestFinished = {}
function TestFinished:test_first_word_done_ignoring_case_and_punctuation()
  for _, s in ipairs({ "done", "Done.", "DONE 2026-12-07", "  done, shipped" }) do lu.assertTrue(M.finished(s), s) end
  for _, s in ipairs({ "undone", "", "in review", "not done" }) do lu.assertFalse(M.finished(s), s) end
  lu.assertFalse(M.finished(nil))
end

TestDerive = {}
function TestDerive:test_states_and_next()
  local items = M.derive(queue({ "a", "b", "c", "d" }, { b = { after = { "a" } }, c = { agent = "c1" } }).items,
                         { merged = {}, deployed = {}, open = { c1 = true }, worktree = { c1 = true }, rex = {} }, 0)
  lu.assertEquals(states(items), { a = "next", b = "waiting", c = "open", d = "queued" })
  lu.assertEquals({ items[1].next, items[4].next, items[2].waiting, items[2].waits_for }, { true, false, true, { "a" } })
end
function TestDerive:test_rex_state_closed_and_worktree()
  local q = queue({ "a", "b", "c" }, { a = { agent = "a1" }, b = { agent = "b1" }, c = { agent = "c1" } })
  local items = M.derive(q.items, no_facts({ open = { a1 = true }, worktree = { a1 = true, b1 = true },
                                             rex = { a1 = "blocked" } }), 0)
  lu.assertEquals(states(items), { a = "blocked", b = "closed", c = "next" })
  lu.assertEquals({ items[1].open, items[2].open }, { true, false })
end
function TestDerive:test_merged_then_deployed_and_done_by_hand()
  -- merged wins over open; deployed wins over merged; a hand-marked done with no merge is "done"
  local q = queue({ "a", "b", "c", "d" }, { a = { agent = "a1" }, b = { agent = "b1", merged_sha = "abc" },
                                           c = { done = true, done_at = 5 }, d = { deployed = true, done = true } })
  local items = M.derive(q.items, no_facts({ merged = { a = "sha" }, deployed = { b = true }, open = { a1 = true, b1 = true },
                                             worktree = { a1 = true, b1 = true } }), 10)
  lu.assertEquals(states(items), { a = "merged", b = "deployed", c = "done", d = "deployed" })
  lu.assertEquals({ items[1].merged, items[2].merged, items[2].deployed, items[3].merged }, { true, true, true, false })
end
function TestDerive:test_a_wait_ends_when_the_other_lands()
  for _, over in ipairs({ { merged_sha = "x" }, { done = true }, { deployed = true } }) do
    local items = M.derive(queue({ "a", "b" }, { a = over, b = { after = { "a" } } }).items, no_facts(), 0)
    lu.assertEquals(items[2].state, "next")
  end
  local items = M.derive(queue({ "b" }, { b = { after = { "gone" } } }).items, no_facts(), 0)
  lu.assertEquals(items[1].state, "next")                               -- an unknown id is ignored
end
function TestDerive:test_only_three_merged_items_from_the_last_day_stay_visible()
  -- five merged items with merged_at 1h..5h ago and one 25h ago: hidden == false for the newest three only
  local now = 100 * DAY
  local over, merged = {}, {}
  for i, id in ipairs({ "m1", "m2", "m3", "m4", "m5", "old" }) do
    over[id] = { merged_at = now - (id == "old" and 25 or i) * HOUR }
    merged[id] = "sha"
  end
  local items = M.derive(queue({ "m1", "m2", "m3", "m4", "m5", "old", "open" }, over).items, no_facts({ merged = merged }), now)
  local hidden = {}
  for _, i in ipairs(items) do hidden[i.id] = i.hidden end
  lu.assertEquals(hidden, { m1 = false, m2 = false, m3 = false, m4 = true, m5 = true, old = true, open = false })
end
function TestDerive:test_merged_at_is_recorded_once_in_seen_and_ages_out()
  local seen = {}
  local q = queue({ "a" })
  local items, changed = M.derive(q.items, no_facts({ merged = { a = "sha" }, seen = seen }), 1000)
  lu.assertTrue(changed); lu.assertEquals({ seen.a.merged_at, items[1].merged_at, items[1].hidden }, { 1000, 1000, false })
  items, changed = M.derive(q.items, no_facts({ merged = { a = "sha" }, seen = seen }), 1000 + 23 * HOUR)
  lu.assertFalse(changed); lu.assertEquals({ items[1].merged_at, items[1].hidden }, { 1000, false })
  items = M.derive(q.items, no_facts({ merged = { a = "sha" }, seen = seen }), 1000 + 25 * HOUR)
  lu.assertEquals(items[1].hidden, true)
  items, changed = M.derive(queue({ "b" }).items, no_facts({ seen = seen }), 5)
  lu.assertFalse(changed); lu.assertNil(seen.b)                            -- nothing merged: nothing written
end
function TestDerive:test_merged_at_reaches_source_items_through_seen()
  local seen = { K1 = { id = "t", title = "T", card_seen_at = 1, merged_at = 77 } }
  local items = M.from_source({ { key = "K1", title = "T" } }, {}, seen, 2)
  lu.assertEquals(items[1].merged_at, 77)
end
function TestDerive:test_merged_but_not_deployed_stays_while_deploys_are_tracked()
  local now = 100 * DAY
  local q = queue({ "a", "b" }, { a = { merged_at = now - 30 * HOUR }, b = { merged_at = now - 30 * HOUR } })
  local items = M.derive(q.items, no_facts({ merged = { a = true, b = true }, deployed = { b = true }, deploy_tracked = true }), now)
  lu.assertEquals({ items[1].hidden, items[2].hidden }, { false, true })
end
function TestDerive:test_finished_rows_and_epics()
  local q = queue({ "a", "b", "c" }, { a = { status = "Done.", epic = "csv" }, b = { epic = "csv", after = { "a" } },
                                     c = { status = "in review" } })
  local items = M.derive(q.items, { merged = {}, deployed = {}, open = {}, worktree = {}, rex = {} }, 0)
  lu.assertEquals(states(items), { a = "finished", b = "next", c = "queued" })   -- b's wait on a is met
  lu.assertEquals(M.epics(items), { csv = false })
  lu.assertEquals({ items[1].finished, items[2].finished }, { true, false })
  lu.assertTrue(M.finished("done 2026-12-07")); lu.assertFalse(M.finished("undone")); lu.assertFalse(M.finished(""))
end
function TestDerive:test_an_epic_is_done_when_all_its_rows_are_finished_or_merged()
  local q = queue({ "a", "b", "c" }, { a = { status = "done", epic = "csv" }, b = { epic = "csv" }, c = { epic = "ui" } })
  local items = M.derive(q.items, no_facts({ merged = { b = true } }), 0)
  lu.assertEquals(M.epics(items), { csv = true, ui = false })
end
function TestDerive:test_inferred_rows_are_never_next()
  local items = queue({ "a" }).items
  local rows = M.infer({ { name = "x1", branch = "agent/x1", sha = "1" } }, {})
  items[#items + 1] = rows[1]
  items = M.derive(items, no_facts({ open = { x1 = true }, worktree = { x1 = true } }), 0)
  lu.assertEquals(states(items), { a = "next", x1 = "open" })
  lu.assertFalse(items[2].next)
end

TestInfer = {}
function TestInfer:test_a_branch_on_another_sorts_after_it()
  local rows = M.infer({ { name = "ui", branch = "agent/ui", sha = "2" }, { name = "api", branch = "agent/api", sha = "1" } },
                       { api = { ui = true } })
  lu.assertEquals({ rows[1].id, rows[2].id, rows[2].stacks_on }, { "api", "ui", "api" })
  lu.assertTrue(rows[1].inferred)
  lu.assertEquals({ rows[1].title, rows[1].agent, rows[1].order, rows[1].stacks_on }, { "agent/api", "api", nil, nil })
end
function TestInfer:test_a_stack_of_three_names_the_nearest_base()
  local rows = M.infer({ { name = "c" }, { name = "b" }, { name = "a" } },
                       { a = { b = true, c = true }, b = { c = true } })
  lu.assertEquals({ rows[1].id, rows[2].id, rows[3].id }, { "a", "b", "c" })
  lu.assertEquals({ rows[2].stacks_on, rows[3].stacks_on }, { "a", "b" })
end
function TestInfer:test_unrelated_branches_keep_their_order()
  local rows = M.infer({ { name = "z" }, { name = "y" } }, {})
  lu.assertEquals({ rows[1].id, rows[2].id }, { "z", "y" })
end

TestFromSource = {}
function TestFromSource:test_cards_become_items_with_the_overlay()
  local seen = {}
  local items = M.from_source({ { key = "K1", title = "Loose card" }, { key = "K2", title = "Loose card" },
                                { key = "K3", id = "#23", title = "CSV export", status = "done", epic = "csv",
                                  after = { "loose-card" }, description = "D.", done_in = "#312" } },
                              { { key = "K2", agent = "a2", after = {}, done = true, merged_sha = "s" } }, seen, 1000)
  lu.assertEquals({ items[1].id, items[2].id, items[3].id }, { "loose-card", "loose-card-2", "#23" })
  lu.assertEquals({ items[1].order, items[2].order, items[3].order }, { 1, 2, 3 })
  lu.assertEquals({ items[2].agent, items[2].done, items[2].merged_sha }, { "a2", true, "s" })
  lu.assertEquals({ items[3].status, items[3].epic, items[3].after, items[3].description, items[3].done_in },
                  { "done", "csv", { "loose-card" }, "D.", "#312" })
  lu.assertEquals({ seen.K1.id, seen.K1.title, seen.K1.card_seen_at }, { "loose-card", "Loose card", 1000 })
end
function TestFromSource:test_a_quiet_week_keeps_overlays_of_cards_that_never_left()
  local now = 100 * DAY
  local overlay = { { key = "K1", agent = "a1", after = { "x" }, done = true } }
  local items = M.from_source({ { key = "K1", title = "T" } }, overlay, { K1 = { id = "t", title = "T", card_seen_at = now - 30 * DAY } }, now)
  lu.assertEquals({ items[1].agent, items[1].after, items[1].done }, { "a1", { "x" }, true })
end
function TestFromSource:test_an_overlay_expires_seven_days_after_its_card_was_first_read_missing()
  local now = 100 * DAY
  local overlay = { { key = "K1", agent = "a1", after = {} } }
  local seen = { K1 = { id = "t", title = "T", card_seen_at = now - 30 * DAY } }
  local _, changed = M.from_source({}, overlay, seen, now)                 -- first read without the card
  lu.assertTrue(changed); lu.assertEquals(seen.K1.missing_since, now); lu.assertNil(seen.K1.overlay_expired)
  local items = M.from_source({ { key = "K1", title = "T" } }, overlay, seen, now + 6 * DAY)   -- back within 7 days
  lu.assertEquals(items[1].agent, "a1"); lu.assertNil(seen.K1.missing_since)
  M.from_source({}, overlay, seen, now + 7 * DAY)                          -- gone again
  M.from_source({}, overlay, seen, now + 15 * DAY)                         -- still gone 8 days later
  lu.assertTrue(seen.K1.overlay_expired)
  items = M.from_source({ { key = "K1", title = "T" } }, overlay, seen, now + 16 * DAY)
  lu.assertNil(items[1].agent)                                             -- expired stays expired
  items = M.from_source({ { key = "K1", title = "T" } }, overlay, seen, now + 17 * DAY)
  lu.assertNil(items[1].agent)
end
function TestFromSource:test_derived_ids_stay_with_their_card()
  local seen = {}
  local items = M.from_source({ { key = "K1", title = "Same" }, { key = "K2", title = "Same" } }, {}, seen, 1)
  lu.assertEquals({ items[1].id, items[2].id }, { "same", "same-2" })
  items = M.from_source({ { key = "K2", title = "Same" }, { key = "K1", title = "Same" } }, {}, seen, 2)   -- reordered
  lu.assertEquals({ items[1].id, items[2].id }, { "same-2", "same" })
  items = M.from_source({ { key = "K3", title = "Same" }, { key = "K2", title = "Same" } }, {}, seen, 3)   -- K1 gone, K3 new
  lu.assertEquals({ items[1].id, items[2].id }, { "same", "same-2" })
  items = M.from_source({ { key = "K2", title = "DEF-9 : Renamed" } }, {}, seen, 4)                       -- a retitle re-derives
  lu.assertEquals(items[1].id, "def-9")
end
function TestFromSource:test_an_empty_card_after_keeps_the_overlay_after()
  local items = M.from_source({ { key = "K1", title = "T", after = {} } }, { { key = "K1", after = { "x" } } }, {}, 1)
  lu.assertEquals(items[1].after, { "x" })
end
function TestFromSource:test_a_card_seen_before_with_no_overlay_is_marked_missing_too()
  local seen = { K1 = { id = "def-127", title = "DEF-127 : Loop", card_seen_at = 10 }, K9 = { sha = "s" } }
  local _, changed = M.from_source({ { key = "K2", title = "Other" } }, {}, seen, 100)
  lu.assertTrue(changed)
  lu.assertEquals(seen.K1.missing_since, 100)
  lu.assertNil(seen.K9.missing_since)                       -- not a card record (a local item's tip)
end
function TestFromSource:test_card_seen_at_moves_at_most_hourly()
  local now = 100 * DAY
  local seen = { K1 = { id = "t", title = "T", card_seen_at = now - 10 } }
  local _, changed = M.from_source({ { key = "K1", title = "T" } }, {}, seen, now)
  lu.assertFalse(changed); lu.assertEquals(seen.K1.card_seen_at, now - 10)
  _, changed = M.from_source({ { key = "K1", title = "T" } }, {}, { K1 = { id = "t", title = "T", card_seen_at = now - 2 * HOUR } }, now)
  lu.assertTrue(changed)
  _, changed = M.from_source({ { key = "K1", title = "Renamed" } }, {}, seen, now)
  lu.assertTrue(changed)
end

TestRow = {}
function TestRow:test_row_fields_and_hints()
  local items = M.derive(queue({ "urgent", "def-128", "w" }, { urgent = { title = "Urgent", deployed = true, done = true },
                                                              ["def-128"] = { title = "Fix login", agent = "a1" },
                                                              w = { title = "W", after = { "def-128" } } }).items,
                         no_facts(), 0)
  lu.assertEquals(M.row(items[1]), "1  urgent  Urgent  -  deployed")
  lu.assertEquals(M.row(items[2]), "2  def-128  Fix login  a1  next")
  lu.assertEquals(M.row(items[3]), "3  w  W  -  waiting  -> waits for def-128")
  local rows = M.infer({ { name = "api", branch = "agent/api" }, { name = "ui", branch = "agent/ui" } }, { api = { ui = true } })
  rows = M.derive(rows, no_facts({ worktree = { api = true, ui = true } }), 0)
  lu.assertEquals(M.row(rows[2]), "-  ui  agent/ui  ui  closed  -> stacks on api  (inferred)")
  lu.assertEquals(M.row(rows[1]), "-  api  agent/api  api  closed  (inferred)")
  items[2].tags = "[Defect]"
  lu.assertEquals(M.row(items[2]), "2  def-128  Fix login [Defect]  a1  next")
end

TestNotes = {}
function TestNotes:test_notes()
  local q = queue({ "feat-9", "feat-23", "feat-19" }, { ["feat-19"] = { status = "done" } })
  local items = M.derive(q.items, no_facts({ merged = { ["feat-23"] = true, ["feat-19"] = true } }), 0)
  items[1].matches = { "feat-9-a", "feat-9-b" }
  lu.assertEquals(M.notes(items, nil), { "feat-9 matches 2 agents; queue link one" })
  lu.assertEquals(M.notes(items, "ROADMAP.md"),
                  { "feat-9 matches 2 agents; queue link one", "feat-23 merged; mark it done in ROADMAP.md" })
end

TestEncode = {}
function TestEncode:test_encode_keeps_only_stored_fields_in_order()
  local q = M.new()
  M.add(q, { title = 'Quote " here', id = "a", after = {} }, 5)
  q.items[1].state = "next"; q.items[1].matches = {}
  lu.assertEquals(M.encode(q), '{"version":1,"items":[{"key":"a","id":"a","title":"Quote \\" here","order":1,' ..
    '"agent":null,"branch":null,"after":[],"done":false,"deployed":false,"done_at":null,"merged_sha":null,"created_at":5}]}\n')
end
function TestEncode:test_encode_suggestions()
  local s = { version = 1, suggestions = {} }
  M.suggest(s, "link", { id = "x", agent = "a1" }, 9)
  lu.assertEquals(M.encode_suggestions(s), '{"version":1,"next_sid":2,"suggestions":[{"sid":"s1","op":"link","id":"x","title":null,' ..
    '"order":null,"agent":"a1","other":null,"deployed":false,"after":[],"created_at":9}]}\n')
end

TestTags = {}
function TestTags:test_project_fields_then_the_pr()
  local item = { meta = { project = { Kind = "Defect", Status = nil },
                          pr = { number = 42, state = "open", review = "approved", checks = "passing" } } }
  lu.assertEquals(M.tags(item, { "Kind", "Status" }), "[Defect] PR #42 checks passing, approved")
end
function TestTags:test_pr_words()
  lu.assertEquals(M.tags({ meta = { pr = { number = 3, state = "draft", checks = "pending" } } }, {}),
                  "PR #3 draft checks pending")
  lu.assertEquals(M.tags({ meta = { pr = { number = 4, state = "open", review = "changes requested" } } }, {}),
                  "PR #4 changes requested")
  lu.assertEquals(M.tags({ meta = { project = { Kind = "Feature", Area = "ui" } } }, { "Area", "Kind" }),
                  "[ui] [Feature]")
  lu.assertEquals(M.tags({}, {}), "")
  lu.assertEquals(M.tags({ meta = { pr = nil, project = nil } }, { "Kind" }), "")
end

-- A read saves queue-seen.json without the lock: it applies only the fields it changed onto the file as it is now,
-- so a mark a write cleared meanwhile stays cleared.
TestMergeSeen = {}
function TestMergeSeen:test_only_this_reads_changes_land()
  local before = { K1 = { id = "a", overlay_expired = true, missing_since = 5 }, K2 = { sha = "s1" } }
  local now = { K1 = { id = "a", overlay_expired = true, missing_since = 5, card_seen_at = 9 },
                K2 = { sha = "s2", moved = true }, K3 = { id = "c" } }
  local fresh = { K1 = { id = "a", card_seen_at = 1 }, K2 = { sha = "s1", branch = "b" } }   -- a write cleared K1
  lu.assertTrue(M.merge_seen(fresh, before, now))
  lu.assertEquals(fresh, { K1 = { id = "a", card_seen_at = 9 }, K2 = { sha = "s2", moved = true, branch = "b" },
                           K3 = { id = "c" } })
  lu.assertFalse(M.merge_seen(fresh, now, now))
end

os.exit(lu.LuaUnit.run())
