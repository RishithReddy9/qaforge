"""U11: three documents (tester guide, admin setup, architecture), and no link to a document that is not there."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_the_three_documents_exist():
    for name in ("TESTER_GUIDE", "ADMIN_SETUP", "ARCHITECTURE"):
        assert (ROOT / "docs" / f"{name}.md").is_file(), name


def test_no_link_points_at_a_missing_document():
    pages = [ROOT / "README.md", ROOT / "CLAUDE.md", ROOT / ".env.example", ROOT / "mcp-servers" / "README.md", *(ROOT / "docs").glob("*.md")]
    missing = []
    for page in pages:
        text = page.read_text(encoding="utf-8")
        for ref in re.findall(r"\]\(([\w./-]+\.md)(?:#[\w-]+)?\)", text):
            if not ref.startswith("http") and not (page.parent / ref).is_file():
                missing.append(f"{page.name}: {ref}")
        missing += [f"{page.name}: {ref}" for ref in re.findall(r"docs/[A-Z_]+\.md", text) if not (ROOT / ref).is_file()]
    assert not missing, missing
