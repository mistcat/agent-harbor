"""A fake `gh` that answers, for the queue's tests. Every test already has a refusing `gh` first on PATH
(tests/rexserver.py, `fakes`); `install` replaces it for one test. Both log each call's argv to `gh.log`.

The response shapes are the plan's assumptions, UNVERIFIED against the real `gh`: see
tests/fixtures/gh/README.md. Every value is made up.
"""
import json
import sys
from pathlib import Path

# The Project query the queue sends (UNVERIFIED beyond the parts a known-good client query uses; see the
# fixtures README). Variables: login (-f), number (-F), c, the cursor (-f, absent on the first page).
GRAPHQL_QUERY = """query($login:String!,$number:Int!,$c:String){ user(login:$login){ projectV2(number:$number){
  items(first:100, after:$c, orderBy:{field:POSITION, direction:ASC}){ pageInfo{ hasNextPage endCursor }
    nodes{ id isArchived
      content{ __typename ... on DraftIssue{ title } ... on Issue{ title number } ... on PullRequest{ title number } }
      fieldValues(first:30){ nodes{ __typename
        ... on ProjectV2ItemFieldSingleSelectValue{ name field{ ... on ProjectV2FieldCommon{ name } } }
        ... on ProjectV2ItemFieldTextValue{ text field{ ... on ProjectV2FieldCommon{ name } } }
        ... on ProjectV2ItemFieldNumberValue{ number field{ ... on ProjectV2FieldCommon{ name } } }
        ... on ProjectV2ItemFieldDateValue{ date field{ ... on ProjectV2FieldCommon{ name } } }
        ... on ProjectV2ItemFieldIterationValue{ title field{ ... on ProjectV2FieldCommon{ name } } }
        ... on ProjectV2ItemFieldUserValue{ users(first:5){ nodes{ login } } field{ ... on ProjectV2FieldCommon{ name } } }
      } } } } } } }"""

# The fields `gh pr list --json` is asked for (UNVERIFIED value shapes; see the fixtures README).
PR_FIELDS = "number,state,isDraft,reviewDecision,statusCheckRollup,mergeCommit,mergedAt,headRefOid,headRefName"

_BODY = '''#!{python}
import json, sys, time
conf = json.load(open({conf!r}))
argv = sys.argv[1:]
with open({log!r}, "a") as f:
    f.write(json.dumps(argv) + "\\n")
time.sleep(conf["delay"])
if argv[:2] == ["auth", "status"]:
    if conf["auth"] == 0:
        sys.stderr.write("github.com\\n  Logged in to github.com account octo (fake)\\n")
    else:
        sys.stderr.write("You are not logged into any GitHub hosts (fake)\\n")
    sys.exit(conf["auth"])
if argv[:2] == ["api", "graphql"] and conf["pages"] is not None:
    cursor = next((a[2:] for a in argv if a.startswith("c=")), None)
    index = 0 if cursor is None else conf["after"].get(cursor)
    if index is None or index >= len(conf["pages"]):
        sys.stderr.write("fake gh: no page after cursor %r\\n" % cursor)
        sys.exit(1)
    if conf["fail_page"] == index:
        sys.stderr.write("fake gh: page %d failed\\n" % index)
        sys.exit(1)
    print(json.dumps(conf["pages"][index]))
    sys.exit(0)
if argv[:2] == ["pr", "list"] and conf["prs"] is not None:
    head = argv[argv.index("--head") + 1] if "--head" in argv else None
    print(json.dumps(conf["prs"].get(head, [])))
    sys.exit(0)
sys.stderr.write("fake gh: unexpected call\\n")
sys.exit(97)
'''


def _items(response):
    return response["data"]["user"]["projectV2"]["items"]


def install(world, *, pages=None, prs=None, auth=0, delay=0.0, fail_page=None) -> Path:
    """Write an answering `gh` into fakes.dir. `pages`: GraphQL responses, one per page, chosen by the `c=<cursor>`
    argument (page n+1 follows page n's endCursor). `prs`: branch -> list of PR dicts, for `pr list --head`.
    `auth`: the exit code of `gh auth status`. `delay`: seconds slept before any answer. `fail_page`: the
    zero-based page that exits 1. Anything else exits 97, as the default fake does."""
    d = world.fakes.dir
    after = {}
    for i, p in enumerate(pages or []):
        try:
            cursor = _items(p)["pageInfo"].get("endCursor")
        except (KeyError, TypeError):            # a page with no items (an error answer): nothing follows it
            cursor = None
        if cursor:
            after[cursor] = i + 1
    prs = None if prs is None else {b: [{**p, "headRefName": p.get("headRefName") or b} for p in lst]
                                     for b, lst in prs.items()}
    conf = d / "gh.json"
    conf.write_text(json.dumps({"pages": pages, "after": after, "prs": prs, "auth": auth, "delay": delay,
                                "fail_page": fail_page}))
    gh = d / "gh"
    gh.write_text(_BODY.format(python=sys.executable, conf=str(conf), log=str(d / "gh.log")))
    gh.chmod(0o755)
    return gh


def calls(world) -> list[list[str]]:
    """Each call's argv (without `gh`), in order."""
    log = world.fakes.dir / "gh.log"
    if not log.exists():
        return []
    return [json.loads(line) for line in log.read_text().splitlines() if line.strip()]


def page(cards, *, has_next=False, cursor=None) -> dict:
    return {"data": {"user": {"projectV2": {"items": {
        "pageInfo": {"hasNextPage": has_next, "endCursor": cursor}, "nodes": list(cards)}}}}}


def _field_value(name, value):
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return {"__typename": "ProjectV2ItemFieldNumberValue", "number": float(value), "field": {"name": name}}
    return {"__typename": "ProjectV2ItemFieldSingleSelectValue", "name": value, "field": {"name": name}}


def card(node_id, title, fields=None, archived=False, kind="DraftIssue", number=None) -> dict:
    """One Project item. `fields` maps a field name to a value: a string is a single-select option, a number a
    number field. `kind` is the content's __typename; `number` is set for Issue and PullRequest. As on the real
    board (sampled 2026-12-08), the title also comes back as a `Title` text value; here it is last."""
    content = {"__typename": kind, "title": title}
    if kind in ("Issue", "PullRequest"):
        content["number"] = number
    values = [_field_value(k, v) for k, v in (fields or {}).items()]
    values.append({"__typename": "ProjectV2ItemFieldTextValue", "text": title, "field": {"name": "Title"}})
    return {"id": node_id, "isArchived": archived, "content": content, "fieldValues": {"nodes": values}}


def pr(number, state, head_sha, **over) -> dict:
    """One `gh pr list --json PR_FIELDS` entry; `over` replaces any field. A MERGED PR gets a merge commit and time."""
    merged = state == "MERGED"
    out = {"number": number, "state": state, "isDraft": False, "reviewDecision": "", "statusCheckRollup": [],
           "mergeCommit": {"oid": "1" * 40} if merged else None,
           "mergedAt": "2026-01-10T12:00:00Z" if merged else None, "headRefOid": head_sha, "headRefName": ""}
    out.update(over)
    return out
