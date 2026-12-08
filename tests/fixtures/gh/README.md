# Fake `gh` fixtures: UNVERIFIED

Every file here was **written by hand** on 2026-12-07, overnight, by a build agent. None was captured from the
real `gh`. Every value is made up (`acme/7`, `octo`, `PVTI_test_<n>`, `0000...` SHAs, sample titles).

The shapes follow the plan's assumptions (`ai-ops/plans/2026-12-06-fleet-queue.md`, Task 2):

- `project-page-1.json`, `project-page-2.json`: two pages of the assumed `gh api graphql` answer for a user's
  Project (`data.user.projectV2.items`, with `pageInfo { hasNextPage endCursor }` and `nodes`). Each node has
  `id`, `isArchived`, `content` (`__typename`, `title`, and `number` for `Issue` and `PullRequest`) and
  `fieldValues.nodes`, one per field type the query's fragments name. The query is `fakegh.GRAPHQL_QUERY`.
- `pr-list.json`: the assumed answer of `gh pr list --json <fakegh.PR_FIELDS>`.

## Still open

Task 2 Step 1 (capturing real samples, read-only) is the controller's, run with Nate. It was **skipped**. So
the plan's Open Questions 4 to 6 are still open:

- **4.** The GraphQL shapes beyond the known-good client query: the `fieldValues` fragments for text, number,
  date, iteration and user fields; `organization(login:)` owners; `Issue` and `PullRequest` content with
  `number`; an integer variable passed with `gh api graphql -F`.
- **5.** The value shapes of `gh pr list --json` fields, especially `statusCheckRollup`, `reviewDecision`
  (empty string or null when there is none?) and `mergeCommit`.
- **6.** What `gh auth status` exits with when signed out, and how a missing `project` scope shows. The fake
  exits with the `auth` code it is given and prints a made-up line.

When the samples are captured, replace these files with the samples' structure (made-up values only), check the
tests in `tests/test_fakegh.py` still pass, and rewrite this README to say when and how they were captured.
Code that parses these shapes (the plan's Tasks 9 and 11) stays marked unverified until then.
