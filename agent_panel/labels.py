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
TICKET = re.compile(r"[a-z]+-\d+(?=-|$)", re.IGNORECASE)  # a worktree name that starts with a ticket id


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


def _ticket(name: str):
    """The ticket id a worktree name starts with, as a match, unless it is wider than CLASH_LABEL_MAX: such an id
    (`implementation-2`) still links the queue, but a boat label falls back to the first-word rule."""
    m = TICKET.match(name)
    return m if m and len(m.group(0)) <= CLASH_LABEL_MAX else None


def _ship_word(name: str) -> str:
    """A worktree name's short label: its ticket id, whole, or its first word when that fits, else SHIP_LABEL."""
    m = _ticket(name)
    if m:
        return m.group(0)
    word = name.split("-", 1)[0]
    return word if 0 < len(word) <= LABEL_MAX else SHIP_LABEL


def _name_words(name: str) -> list[str]:
    """A worktree name's words, a ticket id counting as one."""
    m = _ticket(name)
    return ([m.group(0)] if m else []) + [w for w in name[m.end() if m else 0:].split("-") if w]


def _uncut(name: str, label: str) -> bool:
    """Whether a label is a whole run of the name's words from the start, nothing cut and not the fixed "agent"."""
    words = _name_words(name)
    return any(label == "-".join(words[:k]) for k in range(1, len(words) + 1))


def _candidates(name: str) -> list[str]:
    """A worktree name's possible labels, shortest first: its short label (`_ship_word`), then runs of its words from
    the start, a ticket id counting as one word, up to CLASH_LABEL_MAX. Only the last word may be cut to fit, and only
    when CLASH_MIN_CUT of its letters fit (all of a shorter word); a cut run is the last candidate. A first word is cut
    only when it is the whole name: a longer name keeps "agent" rather than a cut first word."""
    words = _name_words(name)
    out = [_ship_word(name)]
    for k in range(1, len(words) + 1):
        label = "-".join(words[:k])
        cut = len(label) > CLASH_LABEL_MAX
        if cut:
            room = CLASH_LABEL_MAX - len(label) + len(words[k - 1])
            if (k == 1 and len(words) > 1) or room < min(CLASH_MIN_CUT, len(words[k - 1])):
                break
            label = label[:CLASH_LABEL_MAX]
        if label != out[-1]:
            out.append(label)
        if cut:
            break
    return out


def ship_labels(agents: list[Agent]) -> dict[str, str]:
    """Each ship's label. The controller, the session in the repo's main checkout, is "Captain"; so is the flagship,
    unless it runs in another worktree (then it reads like any ship). Every other ship reads the shortest of its
    `_candidates` that no other ship shares, ignoring case, and that isn't "Captain", "crew" or a role: the ticket id
    its worktree name (after any "<repo>:") starts with, "def-127", or the name up to its first "-" when that fits
    LABEL_MAX, or the fixed "agent"; then, while it clashes, more of its words ("deps-gems", "deps-playwr"), up to
    CLASH_LABEL_MAX. Never a word cut short with an ellipsis. Ships still alike with all of that (the same worktree
    name in two repos, say) add a number to it, "harbor-prun-1" and "harbor-prun-2", unless just one of them reads its
    words uncut: that one keeps the label, so "deps-playwr" beside "deps-playwright" reads "deps-playwr" and the other
    "deps-playwr-1"."""
    roots = {a.ship: a for a in agents if a.parent_id is None}
    names = {a.ship: a.ship.rsplit(":", 1)[-1] for a in agents}
    # One Captain: the controller ship if there is one, else the flagship unless it is known to be an agent's worktree.
    captain = next((k for k, r in roots.items() if k and r.controller), None)
    flag = roots.get("")
    if captain is None and "" in names and (flag is None or flag.controller or not flag.worktree):
        captain = ""
    out = {captain: FLAGSHIP_LABEL} if captain is not None else {}
    src = {k: roots[k].worktree if not k and k in roots else name for k, name in names.items() if k != captain}
    cands = {k: _candidates(name) for k, name in src.items()}
    at = dict.fromkeys(cands, 0)
    reserved = {FLAGSHIP_LABEL.lower(), CREW_LABEL, *(r for r, _ in ROLES)}

    def groups() -> list[list[str]]:
        by: dict[str, list[str]] = {}
        for k in cands:
            by.setdefault(cands[k][at[k]].lower(), []).append(k)
        return [keys for low, keys in by.items() if len(keys) > 1 or low in reserved]

    moved = True
    while moved:  # every ship in a clash that has a longer candidate takes it, until none can
        moved = False
        for keys in groups():
            for k in keys:
                if at[k] < len(cands[k]) - 1:
                    at[k] += 1
                    moved = True
    stuck = set()
    for keys in groups():
        # A ship that reads its own words uncut keeps them when every other ship in the clash only reaches that label
        # by a cut or by "agent": `deps-playwr` beside `deps-playwright`, `agent` beside an over-long one-word name.
        whole = [k for k in keys if _uncut(src[k], cands[k][at[k]])]
        if len(whole) == 1 and cands[whole[0]][at[whole[0]]].lower() not in reserved:
            keys = [k for k in keys if k != whole[0]]
        stuck.update(keys)
    taken = reserved | {name.lower() for name in src.values()}  # a number never makes another worktree's name
    for k in cands:
        if k not in stuck:
            out[k] = cands[k][at[k]]
            taken.add(out[k].lower())
    for k in cands:
        if k in stuck:
            n = 1
            while (label := f"{cands[k][at[k]]}-{n}").lower() in taken:
                n += 1
            out[k] = label
            taken.add(label.lower())
    return {k: out[k] for k in names}


def boat_label(a: Agent, names: dict[str, str]) -> str:
    """The label under an agent's boat: its ship's for a ship's own session, its role for a subagent."""
    if not names:
        return ""
    return names.get(a.ship, "") if a.parent_id is None else role(a)
