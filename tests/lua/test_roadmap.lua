-- roadmap.lua: the roadmap-file source's parser (design "Revision 2026-12-07", seam 4) and its file read.
-- The queue's use of it is tested through the launcher (tests/test_queue_roadmap.py, a later task).
local here = debug.getinfo(1, "S").source:gsub("^@", ""):match("^(.*)/[^/]*$") or "."
package.path = here .. "/?.lua;" .. package.path
local H = require("helper")
local lu = require("luaunit")
local R = require("agent_session.roadmap")

-- The design's example file, copied exactly (ai-ops/specs/2026-12-04-fleet-queue-design.md, seam 4).
local EXAMPLE = [[
# Roadmap

| ID      | Title               | Status    | Epic | After   | Description               |
|---------|---------------------|-----------|------|---------|---------------------------|
| feat-23 | CSV export          |           | csv  |         | Export the report as CSV. |
| def-41  | Login redirect loop |           |      |         | See docs/def-41.md.       |
| feat-19 | Bulk import         | done      | csv  |         | Waiting on the release.   |
| feat-27 | Dark mode           |           | ui   | feat-23 | Needs the new tokens.     |

## Done

| ID      | Title       | Status          | Done in |
|---------|-------------|-----------------|---------|
| feat-12 | Saved views | done 2026-12-01 | #312    |
]]

local function ids(cards)
  local out = {}
  for i, c in ipairs(cards) do out[i] = c.id end
  return out
end

TestParse = {}
function TestParse:setUp() H.reset() end
function TestParse:test_the_design_example()
  local r = R.parse(EXAMPLE, "Roadmap")
  lu.assertNil(r.error); lu.assertEquals(r.warnings, {})
  lu.assertEquals(ids(r.cards), { "feat-23", "def-41", "feat-19", "feat-27" })       -- the Done table is never read
  lu.assertEquals({ r.cards[3].status, r.cards[4].after, r.cards[1].epic }, { "done", { "feat-23" }, "csv" })
end
function TestParse:test_the_example_fields()
  local c = R.parse(EXAMPLE, "Roadmap").cards
  lu.assertEquals({ c[1].key, c[1].title, c[1].description, c[1].line }, { "feat-23", "CSV export", "Export the report as CSV.", 5 })
  lu.assertEquals({ c[2].status, c[2].epic, c[2].after, c[2].done_in }, { nil, nil, {}, nil })
end
function TestParse:test_columns_by_name_any_order_any_case_unknown_skipped()
  local r = R.parse("# Roadmap\n| title | Owner | id |\n|---|---|---|\n| One | me | FEAT-1 |\n", "roadmap")
  lu.assertEquals({ r.cards[1].id, r.cards[1].title }, { "feat-1", "One" })
end
function TestParse:test_done_in_column()
  local r = R.parse("# Roadmap\n| ID | Title | Status | Done in |\n|---|---|---|---|\n| a-1 | A | done | #312 |\n", "Roadmap")
  lu.assertEquals({ r.cards[1].status, r.cards[1].done_in }, { "done", "#312" })
end
function TestParse:test_malformed_rows_are_skipped_and_named()
  local r = R.parse("# Roadmap\n| ID | Title |\n|---|---|\n|  | No id |\n| a-1 | A \\| B |\n| a-1 | Again |\n| b-2 |\n", "Roadmap")
  lu.assertEquals(ids(r.cards), { "a-1" }); lu.assertEquals(r.cards[1].title, "A | B")
  lu.assertEquals(r.warnings, { { line = 4, reason = "no ID" }, { line = 6, reason = "repeats a-1" },
                                { line = 7, reason = "no Title" } })
end
function TestParse:test_a_row_with_extra_cells_uses_the_ones_it_has()
  local r = R.parse("# Roadmap\n| ID | Title |\n|---|---|\n| a-1 | A | extra |\n", "Roadmap")
  lu.assertEquals({ ids(r.cards), r.cards[1].title, r.warnings }, { { "a-1" }, "A", {} })
end
function TestParse:test_errors()
  lu.assertEquals(R.parse("# Plans\n", "Roadmap").error, 'no "Roadmap" heading')
  lu.assertEquals(R.parse("# Roadmap\nprose only\n", "Roadmap").error, "no table under Roadmap")
  lu.assertEquals(R.parse("# Roadmap\n| ID | Name |\n|---|---|\n| a-1 | x |\n", "Roadmap").error, "table needs ID and Title")
  lu.assertEquals(R.parse("# Roadmap\n| ID | Name |\n|---|---|\n| a-1 | x |\n", "Roadmap").cards, {})
end
function TestParse:test_section_bounds_and_fences()
  -- a table under a deeper heading inside the section counts; one after the next same-level heading does not;
  -- a "# Roadmap" line or a table inside a ``` fence is never read
  local text = "```\n# Roadmap\n| ID | Title |\n|---|---|\n| x-1 | Fenced |\n```\n## Roadmap\n### Now\n" ..
               "| ID | Title |\n|---|---|\n| a-1 | A |\n## Later\n| ID | Title |\n|---|---|\n| b-1 | B |\n"
  lu.assertEquals(ids(R.parse(text, "Roadmap").cards), { "a-1" })
end
function TestParse:test_a_tilde_fence_inside_the_section_is_skipped()
  local text = "# Roadmap\n~~~\n| ID | Title |\n|---|---|\n| x-1 | Fenced |\n~~~\n| ID | Title |\n|---|---|\n| a-1 | A |\n"
  lu.assertEquals(ids(R.parse(text, "Roadmap").cards), { "a-1" })
end
function TestParse:test_heading_text_trims_closing_hashes_and_case()
  lu.assertEquals(ids(R.parse("## ROADMAP ##\n| ID | Title |\n|---|---|\n| a-1 | A |\n", "Roadmap").cards), { "a-1" })
  lu.assertEquals(ids(R.parse("# Next up\n| ID | Title |\n|---|---|\n| a-1 | A |\n", "Next up").cards), { "a-1" })
  lu.assertEquals(R.parse("#Roadmap\n| ID | Title |\n|---|---|\n| a-1 | A |\n", "Roadmap").error, 'no "Roadmap" heading')
end
function TestParse:test_a_table_needs_its_separator_line()
  lu.assertEquals(R.parse("# Roadmap\n| ID | Title |\n| a-1 | A |\n", "Roadmap").error, "no table under Roadmap")
  lu.assertEquals(ids(R.parse("# Roadmap\n  | ID | Title |\n  | :-- | --: |\n  | a-1 | A |\n", "Roadmap").cards), { "a-1" })
end
function TestParse:test_a_table_ends_at_a_line_that_is_not_a_row()
  local r = R.parse("# Roadmap\n| ID | Title |\n|---|---|\n| a-1 | A |\n\n| b-1 | B |\n", "Roadmap")
  lu.assertEquals(ids(r.cards), { "a-1" })
end
function TestParse:test_numbered_list_when_there_is_no_table()
  local r = R.parse("# Roadmap\n1. FEAT-005: Dark mode\n2. def-9 - Login loop\n3. no id here\n", "Roadmap")
  lu.assertEquals(ids(r.cards), { "feat-005", "def-9" })
  lu.assertEquals({ r.cards[2].title, r.cards[2].status }, { "Login loop", nil })
  lu.assertEquals(r.warnings, { { line = 4, reason = "no ID" } })
end
function TestParse:test_list_items_with_hash_ids_and_no_title()
  local r = R.parse("# Roadmap\n1. #23: CSV export\n2. feat-1:\n3. feat-1: Again\n", "Roadmap")
  lu.assertEquals(ids(r.cards), { "#23", "feat-1" })
  lu.assertEquals(r.warnings, { { line = 3, reason = "no Title" } })
end
function TestParse:test_a_table_wins_over_a_list()
  local r = R.parse("# Roadmap\n1. a-1: From list\n\n| ID | Title |\n|---|---|\n| b-1 | From table |\n", "Roadmap")
  lu.assertEquals(ids(r.cards), { "b-1" })
end
function TestParse:test_after_takes_commas_or_spaces()
  local r = R.parse("# Roadmap\n| ID | Title | After |\n|---|---|---|\n| c-1 | C | a-1, B-2 x-9 |\n", "Roadmap")
  lu.assertEquals(r.cards[1].after, { "a-1", "b-2", "x-9" })        -- unknown ids are dropped later, by derive
end
function TestParse:test_ids_lowercased_but_numbers_kept()
  local r = R.parse("# Roadmap\n| ID | Title |\n|---|---|\n| FEAT-005 | A |\n| #23 | B |\n", "Roadmap")
  lu.assertEquals(ids(r.cards), { "feat-005", "#23" })
end
function TestParse:test_markdown_in_the_id_cell_is_stripped_and_bad_ids_skipped()
  local r = R.parse("# Roadmap\n| ID | Title | After |\n|---|---|---|\n| `feat-1` | A | `feat-2`, **x y** |\n" ..
                    "| [FEAT-2](docs/f2.md) | B | |\n| **def-3** | C | |\n| _def-4_ | D | |\n| feat 5 | E | |\n" ..
                    "| feat-6! | F | |\n", "Roadmap")
  lu.assertEquals(ids(r.cards), { "feat-1", "feat-2", "def-3", "def-4" })
  lu.assertEquals(r.cards[1].after, { "feat-2", "x", "y" })              -- markup gone; unknown ids drop later
  lu.assertEquals(r.warnings, { { line = 8, reason = "bad ID 'feat 5'" }, { line = 9, reason = "bad ID 'feat-6!'" } })
end
function TestParse:test_the_list_ignores_nested_items_and_subsections()
  local r = R.parse("# Roadmap\n1. a-1: One\n   1. b-1: Nested\n  2. b-2: Indented\n2. a-2: Two\n### Later\n" ..
                    "1. c-1: In a subsection\n# Other\n1. d-1: Elsewhere\n", "Roadmap")
  lu.assertEquals(ids(r.cards), { "a-1", "a-2" })
  lu.assertEquals(r.warnings, {})
end
function TestParse:test_a_list_only_in_a_subsection_is_no_list()
  lu.assertEquals(R.parse("# Roadmap\n## Now\n1. a-1: One\n", "Roadmap").error, "no table under Roadmap")
end
function TestParse:test_markdown_status_and_headers()
  local r = R.parse("# Roadmap\n| **ID** | `Title` | *Status* | [Done in](x.md) |\n|---|---|---|---|\n" ..
                    "| a-1 | A | **Done** | #3 |\n| b-1 | B | `done.` | |\n| c-1 | C | _in review_ | |\n", "Roadmap")
  lu.assertNil(r.error)
  lu.assertEquals({ r.cards[1].status, r.cards[1].done_in, r.cards[2].status, r.cards[3].status },
                  { "Done", "#3", "done.", "in review" })
end
function TestParse:test_list_ids_lose_markdown_and_problems_are_named()
  local r = R.parse("# Roadmap\n1. **FEAT-5**: Dark mode\n2. `def-9` - Login\n3. feat-7 no separator\n" ..
                    "4. Feat_8: bad id\n5. just words\n6. feat-9:\n", "Roadmap")
  lu.assertEquals(ids(r.cards), { "feat-5", "def-9" })
  lu.assertEquals(r.warnings, { { line = 4, reason = "no ':' or '-' after feat-7" }, { line = 5, reason = "bad ID 'Feat_8'" },
                                { line = 6, reason = "no ID" }, { line = 7, reason = "no Title" } })
end
function TestParse:test_crlf_line_ends()
  local r = R.parse("# Roadmap\r\n| ID | Title |\r\n|---|---|\r\n| a-1 | A |\r\n", "Roadmap")
  lu.assertEquals({ ids(r.cards), r.cards[1].title }, { { "a-1" }, "A" })
end

TestRead = {}
function TestRead:setUp() H.reset() end
function TestRead:test_read_from_the_main_checkout_with_mtime()
  local dir = H.tmpdir()
  H.write(dir .. "/ROADMAP.md", EXAMPLE)
  H.exec_handler = function(argv)
    if argv[#argv] == dir .. "/ROADMAP.md" then return { ok = true, code = 0, stdout = "1700000000\n", stderr = "" } end
    return { ok = false, code = 1, stdout = "", stderr = "" }
  end
  local r = R.read({ root = dir }, { path = "ROADMAP.md", heading = "Roadmap" })
  lu.assertEquals({ #r.cards, r.mtime, r.error }, { 4, 1700000000, nil })
  H.rmtree(dir)
end
function TestRead:test_a_missing_file()
  local dir = H.tmpdir()
  local r = R.read({ root = dir }, { path = "ROADMAP.md", heading = "Roadmap" })
  lu.assertEquals({ r.cards, r.warnings, r.error, r.mtime }, { {}, {}, "file not found", nil })
  H.rmtree(dir)
end

os.exit(lu.LuaUnit.run())
