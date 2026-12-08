"""Boat labels: each ship's short name and each subagent's role, shown under the hulls."""
import re

from agent_panel.model import Agent

LABEL_MAX = 8  # a ship label under a boat (a whole ticket id may run past it)
CLASH_LABEL_MAX = 11  # a ship label that adds its next word because another ship shares its short one
CLASH_MIN_CUT = 3  # a next word cut shorter than this (unless it is that short) is left out
FLAGSHIP_LABEL = "Captain"  # the controller: the main checkout's session, or the flagship when nothing says otherwise
CREW_LABEL = "crew"  # a subagent whose role can't be told
SHIP_LABEL = "agent"  # a worktree whose first word is too long to show whole
# A subagent's role, from the first of these word stems in its description (then in its agent type).
ROLES = (("review", ("review", "reviewer", "audit", "verify", "check")),
         ("plan", ("plan", "design", "spec")),
         ("fix", ("fix", "debug", "repair")),
         ("test", ("test", "tests", "qa", "suite")),
         ("explore", ("explore", "find", "search", "investigate", "look", "locate", "survey", "research", "read")),
         ("docs", ("doc", "docs", "document", "readme")),
         ("build", ("build", "implement", "write", "add", "make", "create", "port", "refactor", "wave")))
TICKET = re.compile(r"(?:def|feat)-\d+(?=-|$)", re.IGNORECASE)  # a worktree name that starts with a ticket id


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z]+", text.lower())


def role(a: Agent) -> str:
    """A subagent's role for its boat label: "review" for "Opus review of the diff", "explore" for an Explore agent,
    "crew" when neither its description nor its type tells."""
    for text in (a.label, a.agent_type):
        words = _words(text)
        for name, stems in ROLES:
            if any(w in stems or any(w == s + end for end in ("s", "er", "ers", "ing", "ed")) for s in stems for w in words):
                return name
    return CREW_LABEL


def _ship_word(name: str) -> str:
    """A worktree name's short label: its ticket id, whole, or its first word when that fits, else SHIP_LABEL."""
    m = TICKET.match(name)
    if m:
        return m.group(0)
    word = name.split("-", 1)[0]
    return word if 0 < len(word) <= LABEL_MAX else SHIP_LABEL


def _clash_word(name: str, short: str) -> str:
    """A worktree name's label when another ship shares its short one: the ticket id or first word, whole, and the
    next word, cut to fit CLASH_LABEL_MAX ("deps-playwright" reads "deps-playwr"). A next word with no room for
    CLASH_MIN_CUT letters is left out; a first word that doesn't fit either leaves the short label."""
    m = TICKET.match(name)
    head = m.group(0) if m else name.split("-", 1)[0]
    if not head:
        return short
    nxt = name[len(head):].lstrip("-").split("-", 1)[0]
    room = CLASH_LABEL_MAX - len(head) - 1
    if nxt and room >= min(CLASH_MIN_CUT, len(nxt)):
        return f"{head}-{nxt[:room]}"
    return head if len(head) <= CLASH_LABEL_MAX else short


def ship_labels(agents: list[Agent]) -> dict[str, str]:
    """Each ship's short label. The controller, the session in the repo's main checkout, is "Captain"; so is the
    flagship, unless it runs in another worktree (then it reads like any ship). Every other ship reads the ticket id
    its worktree name (after any "<repo>:") starts with, "def-127" or "feat-255", kept whole, or else the name up to
    its first "-" when that fits LABEL_MAX, or else the fixed "agent": never a word cut short with an ellipsis.
    Ships whose short labels clash, ignoring case, read their names' next word too (see `_clash_word`), so
    "deps-gems" and "deps-playwright" read "deps-gems" and "deps-playwr" while a lone "deps-x" reads "deps".
    Labels are unique, ignoring case, and never read "Captain", "crew" or a role: ships that would still share one
    (the same worktree name in two repos, say) get a numbered label instead, e.g. "harbor-1" and "harbor-2"."""
    roots = {a.ship: a for a in agents if a.parent_id is None}
    names = {a.ship: a.ship.rsplit(":", 1)[-1] for a in agents}
    # One Captain: the controller ship if there is one, else the flagship unless it is known to be an agent's worktree.
    captain = next((k for k, r in roots.items() if k and r.controller), None)
    flag = roots.get("")
    if captain is None and "" in names and (flag is None or flag.controller or not flag.worktree):
        captain = ""
    out = {captain: FLAGSHIP_LABEL} if captain is not None else {}
    src = {k: roots[k].worktree if not k and k in roots else name for k, name in names.items() if k != captain}
    full = {k: _ship_word(name) for k, name in src.items()}
    taken = {FLAGSHIP_LABEL.lower(), CREW_LABEL, *(r for r, _ in ROLES)}

    def grouped(labels: dict[str, str]) -> dict[str, list[str]]:
        groups: dict[str, list[str]] = {}
        for k, label in labels.items():
            groups.setdefault(label.lower(), []).append(k)
        return groups

    clashes, wide = [], {}
    for low, keys in grouped(full).items():
        if len(keys) == 1 and low not in taken:
            out[keys[0]] = full[keys[0]]
            taken.add(low)
        elif len(keys) == 1:  # a lone ship on a reserved word: numbered
            clashes += keys
        else:
            wide.update({k: _clash_word(src[k], full[k]) for k in keys})
    for low, keys in grouped(wide).items():  # widened labels that are still alike are numbered too
        if len(keys) == 1 and low not in taken:
            out[keys[0]] = wide[keys[0]]
            taken.add(low)
        else:
            clashes += keys
    for k in clashes:
        n = 1
        while (label := (full[k] if TICKET.fullmatch(full[k]) else full[k][:LABEL_MAX - len(f"-{n}")]) + f"-{n}").lower() in taken:
            n += 1
        out[k] = label
        taken.add(label.lower())
    return {k: out[k] for k in names}


def boat_label(a: Agent, names: dict[str, str]) -> str:
    """The label under an agent's boat: its ship's for a ship's own session, its role for a subagent."""
    if not names:
        return ""
    return names.get(a.ship, "") if a.parent_id is None else role(a)
