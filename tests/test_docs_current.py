"""krew's docs stay current, as refusals (2026-11-30, the User: "Let's do a good documentation of the whole open source
piece and keep current in repo and git").

VERSION names the release; CHANGELOG.md must carry it; every docs/*.md page is linked from docs/README.md; every
relative link in the README and the docs leads to a file this repository carries; no page says 'this release' beside
another version. CI runs this on every push, and the public build runs krew's CI before anything is published.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LINK = re.compile(r"\]\(([^)#\s]+)(?:#[^)]*)?\)")
VERSION_RX = re.compile(r"\b\d+\.\d+\.\d+\b")


def version(root: Path = ROOT) -> str:
    return (root / "VERSION").read_text(encoding="utf-8").strip()


def problems(root: Path = ROOT) -> list[str]:
    out = []
    v = version(root)
    if not re.fullmatch(r"\d+\.\d+\.\d+", v):
        out.append("VERSION is not a version: %r" % v)
    ch = (root / "CHANGELOG.md").read_text(encoding="utf-8") if (root / "CHANGELOG.md").is_file() else ""
    if not re.search(r"(?m)^## %s\b" % re.escape(v), ch):
        out.append("CHANGELOG.md has no '## %s' entry" % v)
    idx_p = root / "docs" / "README.md"
    idx = idx_p.read_text(encoding="utf-8") if idx_p.is_file() else ""
    if not idx:
        out.append("docs/README.md (the docs index) is missing")
    for p in sorted((root / "docs").glob("*.md")):
        if p.name != "README.md" and "](%s)" % p.name not in idx:
            out.append("docs/%s is not linked from docs/README.md" % p.name)
    readme = (root / "README.md").read_text(encoding="utf-8")
    for need in ("](docs/README.md)", "](CHANGELOG.md)"):
        if need not in readme:
            out.append("README.md does not link %s" % need[2:-1])
    for p in [root / "README.md", root / "CHANGELOG.md"] + sorted((root / "docs").glob("*.md")):
        if not p.is_file():
            continue
        text = p.read_text(encoding="utf-8")
        for m in LINK.finditer(text):
            target = m.group(1)
            if re.match(r"[a-z]+:", target):
                continue
            if not (p.parent / target).resolve().exists():
                out.append("%s links %s, which is not in the repository" % (p.relative_to(root), target))
        for i, line in enumerate(text.splitlines(), 1):
            if re.search(r"(?i)this release", line):
                other = [x for x in VERSION_RX.findall(line) if x != v]
                if other:
                    out.append("%s:%d says 'this release' beside %s" % (p.relative_to(root), i, ", ".join(other)))
    return out


def test_the_docs_are_current():
    assert not problems(), "\n".join(problems())


def _copy(tmp_path: Path) -> Path:
    import shutil
    r = tmp_path / "repo"
    (r / "docs").mkdir(parents=True)
    for f in ("README.md", "CHANGELOG.md", "VERSION"):
        shutil.copy2(ROOT / f, r / f)
    for p in (ROOT / "docs").glob("*.md"):
        shutil.copy2(p, r / "docs" / p.name)
    for d in ("crew", "engines", "ms", "souls", "plugins/crissa-wall"):
        (r / d).mkdir(parents=True, exist_ok=True)
        (r / d / "README.md").write_text("x\n", encoding="utf-8")
    for f in ("LICENSE", "NOTICE", "THIRD-PARTY-NOTICES.md"):
        (r / f).write_text("x\n", encoding="utf-8")
    return r


def test_the_copy_is_clean(tmp_path):
    r = _copy(tmp_path)
    assert [p for p in problems(r) if "not in the repository" not in p] == []


def test_a_version_without_a_changelog_entry_is_refused(tmp_path):
    r = _copy(tmp_path)
    (r / "VERSION").write_text("9.9.9\n", encoding="utf-8")
    assert any("no '## 9.9.9' entry" in p for p in problems(r))


def test_a_page_missing_from_the_index_is_refused(tmp_path):
    r = _copy(tmp_path)
    (r / "docs" / "NEW.md").write_text("# New\n", encoding="utf-8")
    assert any("docs/NEW.md is not linked" in p for p in problems(r))


def test_a_dead_link_is_refused(tmp_path):
    r = _copy(tmp_path)
    (r / "docs" / "README.md").write_text((r / "docs" / "README.md").read_text(encoding="utf-8")
                                          + "\n[gone](GONE.md)\n", encoding="utf-8")
    assert any("GONE.md" in p for p in problems(r))


def test_another_version_beside_this_release_is_refused(tmp_path):
    r = _copy(tmp_path)
    (r / "CHANGELOG.md").write_text((r / "CHANGELOG.md").read_text(encoding="utf-8")
                                    + "\nThis release (0.0.1) adds nothing.\n", encoding="utf-8")
    assert any("0.0.1" in p for p in problems(r))


def test_a_readme_without_the_docs_links_is_refused(tmp_path):
    r = _copy(tmp_path)
    t = (r / "README.md").read_text(encoding="utf-8").replace("](docs/README.md)", "]()")
    (r / "README.md").write_text(t, encoding="utf-8")
    assert any("docs/README.md" in p for p in problems(r))
