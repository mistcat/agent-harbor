# Fake-rex test coverage inventory

Every test in `tests/test_agent_session.py`, mapped to the outcome test(s) in `tests/test_outcomes.py`
that assert the same behaviour against a private Rex server (or to the section that says why it needs
none). Nothing in it may be lost without a line here.

## Tests that ran a command against the fake rex

Any test whose command calls `rex` (canned ids `sess-1`/`agent-b`, `FAKE_SESSIONS`, `split_call`,
`calls()`/`rex_call`/`agent_args`), or that dies in the same command before reaching it. Deleted from
`tests/test_agent_session.py` in Task 6, with the fake rex, when `bin/agent-session` became the `rex do` launcher.

Config and usage:

- test_new_branches_from_detected_base_and_copies_files → test_copy_files_several_entries_and_subdirectory
  (several entries, subdirectory, exact "not found" warning), test_new_starts_from_origin_base_not_the_stale_local_one
  (HEAD == origin/trunk while local trunk lags), test_new_saves_rex_id_matching_live_session
- test_config_is_never_executed → test_config_is_never_executed, test_config_with_command_substitution_in_prefix_is_refused_not_run
- test_copy_files_rejects_escaping_paths → test_invalid_config_values_are_refused[COPY_FILES=…] (exact message, no worktree)
- test_invalid_values_are_refused → test_invalid_config_values_are_refused (exact stderr per case, `controller` and `new`)
- test_unknown_key_warns_but_runs → test_unknown_config_key_warns_but_runs (exact unknown-key and no-`=` warnings)
- test_panel_config_value_must_be_0_or_1 → test_invalid_config_values_are_refused[PANEL=yes]
- test_new_falls_back_to_master_without_origin_head → test_new_falls_back_to_master_without_origin_head
- test_default_prefix_is_repo_dir_name_and_label_uses_it → test_new_opens_session_with_agent_tests_and_panel, test_new_full_output
- test_prefix_from_config_is_used_in_rex_label → test_config_prefix_labels_session_and_names_inbox
- test_usage_lists_panel → test_usage_text_and_exit_code (exact text, exit 1)
- test_usage_runs_from_outside_a_repo → test_usage_outside_a_repo

Prompts and models:

- test_preamble_includes_agent_rules_and_task → test_agent_prompt_includes_project_rules_and_task,
  test_golden_agent_prompt, test_golden_agent_prompt_with_rules, test_prompt_with_quotes_and_newlines_arrives_intact
- test_agent_gets_name_and_xdg_inbox → test_config_prefix_labels_session_and_names_inbox (recorded env)
- test_controller_passes_model_advisor_and_rules → test_controller_session_and_prompt, test_controller_rules_appended,
  test_golden_controller_prompt, test_golden_controller_prompt_with_rules_and_extra
- test_controller_models_from_config_and_env → test_controller_models_from_config_and_env
- test_controller_practice_doc_defaults → test_controller_session_and_prompt, test_controller_uses_project_practice_doc
- test_controller_is_told_to_watch_the_inbox_with_monitor → test_controller_session_and_prompt, test_golden_controller_prompt

Panel:

- test_new_opens_panel_beside_agent_pane_in_worktree → test_new_opens_session_with_agent_tests_and_panel,
  test_new_layout_and_tests_tab (panel rect x 0.65 width 0.35, Claude focused, Agent tab active)
- test_controller_opens_panel_in_main_checkout → test_controller_session_and_prompt, test_controller_layout_and_shell_tab
- test_panel_off_by_config_or_env → test_panel_off_by_env_and_config (controller), test_new_panel_off_by_config_and_env (new)
- test_env_panel_overrides_config → test_panel_off_by_env_and_config (last step)
- test_missing_agent_panel_skips_with_note → test_missing_agent_panel_never_fails (controller, panel, rexclaude),
  test_new_without_agent_panel (new)
- test_failed_split_never_fails_the_command → covered by the missing-agent-panel tests above (a panel problem
  never fails the command). A failed `rex split` itself can't be induced on a real server: **manual case**.
- test_panel_command_targets_controller_by_default → test_panel_command_beside_controller_and_named_agent, test_panel_command_layout
- test_panel_command_targets_named_agent_worktree → test_panel_command_beside_controller_and_named_agent
- test_panel_command_ignores_panel_off_and_dies_when_not_open → test_panel_command_ignores_panel_off, test_panel_errors

done:

- test_done_removes_merged_worktree_and_branch → test_done_closes_session_and_removes_worktree
- test_done_refuses_unmerged_commits → test_done_refuses_uncommitted_and_unmerged

rexclaude:

- test_rexclaude_default_in_repo_runs_controller → test_rexclaude_in_repo_runs_controller
- test_rexclaude_extra_prompt_is_appended_to_controller_prompt → test_rexclaude_prompt_words_extend_controller_prompt
- test_rexclaude_solo_creates_labeled_session_with_panel → test_rexclaude_solo_session, test_rexclaude_solo_passes_claude_config_dir_through,
  test_rexclaude_solo_layout
- test_rexclaude_solo_without_prompt_passes_none → test_rexclaude_solo_without_prompt_and_panel_off
- test_rexclaude_solo_honors_model_env → test_rexclaude_solo_without_prompt_and_panel_off
- test_rexclaude_outside_repo_falls_back_to_solo_with_note → test_rexclaude_outside_repo_note
- test_rexclaude_panel_off_by_env → test_rexclaude_solo_without_prompt_and_panel_off
- test_rexclaude_missing_agent_panel_never_fails → test_missing_agent_panel_never_fails
- test_rexclaude_open_solo_session_is_switched_to_not_duplicated → test_rexclaude_solo_reopen_switches
- test_rexclaude_bad_model_env_refused → test_rexclaude_bad_model_env_refused (both variables, solo and controller)
- test_rexclaude_help → test_rexclaude_help (exact text, `-h` and `--help`, in and outside a repo)
- test_rexclaude_works_through_a_symlink → test_rexclaude_works_through_a_symlink
- test_rexclaude_opted_in_repo_uses_project_script → test_rexclaude_opt_in_runs_project_script
- test_rexclaude_repo_script_ignored_without_opt_in → test_rexclaude_opt_in_runs_project_script (first half)
- test_rexclaude_opt_in_value_must_be_true → test_rexclaude_opt_in_must_be_exactly_true
- test_rexclaude_opted_in_without_executable_script_errors → test_rexclaude_opt_in_refuses_unusable_script
- test_rexclaude_solo_ignores_opt_in → test_rexclaude_solo_ignores_opt_in

Finding sessions by saved ID:

- test_controller_records_its_rex_session_id → test_controller_session_and_prompt (controller-rex-id file)
- test_a_renamed_controller_is_found_by_its_recorded_id → test_controller_found_by_saved_id_after_rename (controller and panel)
- test_a_stale_recorded_id_falls_back_to_the_label → test_stale_controller_id_falls_back_to_label
- test_new_saves_the_rex_id_in_the_worktrees_env → test_new_saves_rex_id_matching_live_session
- test_new_saves_the_rex_id_with_no_env_to_copy → test_rex_id_saved_with_no_env_to_copy
- test_without_an_ignored_env_the_id_goes_in_the_worktrees_git_dir → test_rex_id_in_worktree_git_dir_when_env_not_ignored
- test_a_renamed_agent_session_is_found_by_its_id → test_renamed_agent_found_by_saved_id (ls, peek, panel, done)
- test_a_saved_id_that_is_gone_is_closed_even_if_the_label_is_taken → test_saved_id_gone_while_label_taken,
  test_done_never_kills_an_impostor
- test_a_worktree_with_no_saved_id_falls_back_to_the_label → test_agent_without_saved_id_falls_back_to_the_label
- test_the_id_is_saved_on_its_own_line_and_read_back_clean → test_rex_id_on_its_own_line_after_env_without_final_newline,
  test_crlf_and_quoted_rex_id_read_back_clean

Absolute-path launches and missing tools:

- test_agent_claude_is_launched_by_absolute_path → test_claude_is_launched_by_absolute_path
- test_controller_claude_is_launched_by_absolute_path → test_claude_is_launched_by_absolute_path
- test_rexclaude_solo_claude_is_launched_by_absolute_path → test_claude_is_launched_by_absolute_path
- test_missing_claude_dies_before_opening_anything → test_missing_claude_dies_before_opening_anything

## Inbox (on the private-server world since Task 6)

These run `agent-session inbox` against a temp inbox. Since Task 6 the launcher loads the config through
`rex do`, so they use the outcome tests' private-server `world` (bodies unchanged). Outcome tests already cover which inbox is read
(test_inbox_uses_the_config_prefix), the outside-a-repo error (test_inbox_outside_a_repo) and a bad
config (test_inbox_with_invalid_config_refuses).

- test_inbox_env_override_and_reading
- test_follow_prints_report_that_arrives_later_and_archives_it
- test_follow_prints_two_reports_in_one_interval_oldest_first_once
- test_follow_survives_a_competing_plain_inbox_and_each_report_prints_once
- test_follow_skips_an_unreadable_report_and_keeps_going
- test_archiving_never_overwrites_an_earlier_report_of_the_same_name
- test_follow_prints_reports_already_waiting
- test_follow_waits_for_an_inbox_that_does_not_exist_yet
- test_follow_ignores_dotfile_temp_until_renamed
- test_follow_exits_promptly_on_signal
- test_follow_and_wait_are_mutually_exclusive
- test_follow_rejects_bad_interval
- test_timeout_does_not_go_with_follow
- test_interval_needs_follow
- test_plain_inbox_and_wait_output_unchanged
- test_wait_keeps_waiting_past_an_unreadable_report
- test_wait_prints_a_report_that_arrives_after_an_unreadable_one
- test_plain_inbox_says_no_reports_when_it_could_print_none
- test_plain_inbox_says_no_reports_when_another_reader_claimed_them
- test_closed_output_leaves_reports_unread
- test_follow_whose_reader_exits_leaves_the_report_unread
- test_peek_prints_unread_reports_and_leaves_them
- test_count_prints_the_number_of_unread_reports
- test_count_works_before_the_inbox_exists
- test_peek_and_count_stand_alone

## Stop hook (no rex)

`bin/agent-stop-hook` is not part of the rewrite and these never call rex. They must survive the deletion of `test_agent_session.py` (where they go is not settled here).

- test_hook_writes_report_only_when_both_vars_set
- test_hook_defers_to_a_project_that_wires_its_own_copy
- test_hook_reports_from_a_worktree_with_an_unwired_copy
- test_one_report_when_the_project_wires_its_own_copy
- test_one_report_when_the_project_wires_the_user_level_install
- test_one_report_when_the_project_wires_a_path_that_resolves_to_the_running_hook
- test_mentions_outside_hooks_never_count
- test_hook_skips_a_report_with_no_message
- test_hook_falls_back_to_the_transcripts_last_text
- test_hook_skips_when_the_transcript_has_no_text_either

## Manual cases (not inducible against a real Rex server)

- A failed `rex split` (the panel's split call itself failing) never fails `new`/`controller`/rexclaude.
  The outcome tests cover the same guarantee for a missing agent-panel only.

Induced, so not manual: a failure after the session is created (`test_failure_after_session_creation_rolls_back`:
a read-only `.env` is copied read-only, so saving the Rex ID fails after `rex new`).

## Trigger assumptions for the rewrite

Some outcome tests induce their condition through today's mechanics; the rewrite must keep these:

- test_failure_after_session_creation_rolls_back makes the repo `.env` mode 0444 and relies on the copied `.env`
  keeping that mode and on the Rex ID being appended to it in place (not written via a new file and rename). The
  rewrite must preserve the copied file's mode and append in place, as the bash does today.
- test_new_layout_and_tests_tab and test_controller_layout_and_shell_tab set `$SHELL` to a recording fake: the
  Tests/Shell tabs must exec the caller's `$SHELL` explicitly (bin/agent-session:287, :546), not Rex's default shell.

## Outcome tests with no fake-rex ancestor (new coverage)

test_failed_setup_rolls_back, test_branch_conflict_fails_without_leftovers, test_done_*, test_ls_shows_open_and_closed,
test_ls_exact_lines, test_peek_without_open_session_fails, test_peek_default_line_count_and_unwrapped_lines,
test_new_full_output, test_new_no_track, test_new_on_existing_branch, test_branch_option_rollback_keeps_user_branch,
test_failure_after_session_creation_rolls_back, test_new_fails_when_fetch_fails, test_new_prompt_file*,
test_new_without_prompt_gives_claude_no_argument, test_new_refuses_existing_*, test_controller_warns_when_main_checkout_is_off_base,
test_in_pane_* (REX_BLOCK/REX_SERVER set: the caller's session is unchanged), test_*_layout*.
`test_repo_path_with_space` was a strict xfail (bash bug: the main checkout root was cut at its first space); Task 7 fixed the root lookup (Lua `util.repo_root`, and `sed` instead of `awk` in `bin/agent-session-legacy` and `bin/rexclaude`) and it now passes.

## Intended deviations (accepted at the Task 6 review)

Places where the rewrite knowingly differs from the bash, so no test should pin the old behaviour:

- A failed Rex session listing (`rexids`) dies (`agent-session: can't list Rex sessions: …`) instead of reading as
  "no session open", so a broken listing can't start a second controller or duplicate an agent session.
- `util.is_file` treats an unreadable file as absent (bash `[[ -f ]]` would count it); this affects the config file,
  the project practice doc and saved-ID files.
- SIGTERM sent to the launcher's pid alone waits for `rex do` to finish before the launcher exits (its traps clean up
  the temp file). Ctrl-C (the whole process group) and `inbox`, which `exec`s bash, are unaffected.
- With no reachable Rex server every subcommand, usage included, fails with one `agent-session:` line and Rex's exit
  status (4 for "no server, autostart disabled"); Rex is required (spec decision 7).

Accepted at the Task 7 review (`new`, `done`, `ls`, `peek` in Lua):

- A failed Rex call made from Lua (session create, attach, Tests window, view, format) exits 1 with an
  `agent-session:` message in our words. Lua Rex calls have no CLI exit status to pass on.
- An option given without its value (`--branch`, `--prompt`, `--prompt-file` as the last argument) prints usage and
  exits 1. Bash died with "unbound variable".
- With `SHELL` unset, `new` dies cleanly (`agent-session: SHELL is not set`) and rolls back.
- `jq` is no longer required by `new`, `done`, `ls` or `peek`.
- The Claude block in the Agent tab has no label of its own; the server names it `shell`.
- `done`: a failing `git status --porcelain` in the worktree is now fatal (git's error, git's status). Bash ignored it.
- An interrupted `new` (SIGINT/SIGTERM) rolls back from the launcher's journal, as bash's EXIT trap did. Rex's own
  `Error: interrupted` line from `rex do` comes before the `== Setup failed; rolling back` notice on stderr.

Task 9 (`controller`, `panel`, `rexclaude --solo` in Lua):

- `controller` and `rexclaude --solo` look up `claude` only when they are about to open a session, so switching to
  an open controller or solo session works with no `claude` on PATH (tests/test_switch_without_claude.py). Bash
  checked for `claude` first.
- `controller` with `SHELL` unset dies cleanly (`agent-session: SHELL is not set`) before opening anything. Bash
  opened the session, then died with "SHELL: unbound variable".
- `jq` is no longer required by `controller`, `panel` or `rexclaude`.
- The app switch (`show_in_app`) is the same CLI form (`rex client ls --json`, then `rex -C <app> do
  session.select`), silent and best effort: it never prints or fails the command. It can't be exercised on the
  private server (no app client); the Lua unit suite covers the choice of app with a canned listing.
- `rexclaude --solo` (or outside a repo) with no reachable Rex server fails with one `rexclaude:` line and Rex's
  exit status, as `agent-session` does. In a repo, rexclaude still hands off to `agent-session controller`.
