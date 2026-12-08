"""The fleet queue's docs (Phase B, Task 19): the controller's practice, the README and the reference docs name every
command, key and source, and keep the voice rules (no em dashes)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EM = "—"


def test_practice_doc_teaches_the_queue_rules():
    text = (ROOT / "agent_panel" / "assets" / "controller-practice.md").read_text()
    assert "## Up next" in text and EM not in text
    for must in ("agent-session queue suggest", "never apply", "agent-session queue setup",
                 "agent-session queue add", "Done in", "done <date>", "queue --json"):
        assert must in text, must
    assert text.index("## Merging") < text.index("## Up next")


def test_docs_list_every_queue_subcommand_key_and_source():
    text = (ROOT / "docs" / "agent-session.md").read_text() + (ROOT / "docs" / "project-config.md").read_text()
    for word in ("queue add", "queue order", "queue link", "queue after", "queue done", "queue rm", "queue suggest",
                 "queue apply", "queue reject", "queue setup", "queue sync", "DEPLOY_REF", "DEPLOY_TAG_PATTERN",
                 "MERGE_CHECK", "QUEUE_SOURCE", "QUEUE_META", "QUEUE_NUDGE", "QUEUE_LOW", "roadmap-file", "gh-project"):
        assert word in text, word
    assert "## Up next and the queue" in (ROOT / "docs" / "agent-session.md").read_text()
    assert "## Feeding Up next" in (ROOT / "README.md").read_text()


def test_the_panel_doc_names_the_queue_read_and_up_next():
    text = (ROOT / "docs" / "agent-panel.md").read_text()
    promise = text[text.index("## Read-only promise"):]
    assert "agent-session queue --json" in promise and "gh" in promise
    for must in ("Up next", "off-list", "review & delete", "coal"):
        assert must in text, must


def test_the_new_doc_text_has_no_em_dash():
    for rel in ("README.md", "docs/agent-session.md", "docs/agent-panel.md", "ai-ops/local-config/agent-session-lua.md"):
        assert EM not in (ROOT / rel).read_text(), rel
