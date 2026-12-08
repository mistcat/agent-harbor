# Fake `gh` fixtures: structure checked against real samples

Every value here is made up (`acme/7`, `octo`, `PVTI_test_<n>`, `0000...` SHAs, sample titles). The files were
written by hand on 2026-12-07. On **2026-12-08** the controller captured three read-only samples with Nate
(plan Task 2 Step 1): `gh auth status`, two pages of the plan's GraphQL query (`fakegh.GRAPHQL_QUERY`, with
`first:5`) against one real **user-owned** Project, and `gh pr list --json <fakegh.PR_FIELDS>` in this repo. The
raw samples stay outside the repo. Only their structure was carried over here.

- `project-page-1.json`, `project-page-2.json`: two pages of the `gh api graphql` answer for a user's Project
  (`data.user.projectV2.items`, with `pageInfo { hasNextPage endCursor }` and `nodes`).
- `pr-list.json`: the answer of `gh pr list --json <fakegh.PR_FIELDS>`.

## Verified by the samples (Open Questions 4 to 6, as far as they go)

- The query works as written under `user(login:)`, and cursor paging works. Page 1 had `hasNextPage: true` and
  a 40-character `endCursor`, and page 2 accepted it.
- Field values seen: `ProjectV2ItemFieldTextValue` and `ProjectV2ItemFieldSingleSelectValue`, each with
  `field { name }`.
- **The card's title also comes back as a field value:** a text value with field name `Title`, equal to
  `content.title`. It is not user metadata. Parsers must skip it, not count it twice.
- **The order of field values varies from card to card** (`Status` before `List` on one card, after it on
  another). Parsers must go by field name, never by position.
- Single-select fields on a real board: `List` (`Backlog`, `Focus`), `Status` (`Todo`, `In Progress`), `Kind`
  (`Feature`, `Defect`, `Infrastructure`).
- **Real titles are the key, a space, an em dash (U+2014), a space, then the title.** The fixtures use that form.
- Every sampled card was a `DraftIssue` with `isArchived: false`.
- `gh auth status` exits 0 when signed in.
- `gh pr list --json`: `state` is an uppercase enum (`MERGED` seen); `reviewDecision` is the empty string when
  there is no review, not null; `statusCheckRollup` is `[]` with no checks; `mergeCommit` is `{ "oid": <40 hex> }`;
  `mergedAt` is an ISO-8601 string ending in `Z`; `headRefOid` is 40 hex; `isDraft` is a bool.

## Still assumed (unsampled)

- The number, date, iteration and user fragments: **accepted, no sample**. No values of those types came back,
  so their value shapes in the fixtures are guesses.
- `Issue` and `PullRequest` cards (with `number`) and archived cards: **unsampled, assumed**.
- `organization(login:)` owners: **unverified**. Task 9 reports `user` owners only.
- An integer variable passed with `gh api graphql -F`.
- Open PRs: assumed `mergeCommit: null` and `mergedAt: null`. Check-run entries inside `statusCheckRollup` are
  assumed too (only `[]` was seen).
- What `gh auth status` exits with when signed out, and how a missing `project` scope shows. The fake exits with
  the `auth` code it is given and prints a made-up line.

Code that parses the assumed shapes (the plan's Tasks 9 and 11) says so where it does.
