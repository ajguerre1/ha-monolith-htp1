"""Every acceptance criterion must name a test that actually exists.

Each requirements doc promises a table mapping each AC to the test that proves it. That promise
is only worth something if it stays true, and it does not stay true on its own: test names get
sharper as behaviour gets clearer, tests get split, and the doc quietly stops matching.

This was not hypothetical. A traceability audit at the end of M1 found **nine of twenty-one**
criteria naming tests that no longer existed under those names. Every one turned out to be a
rename or a split rather than missing coverage — but that is exactly the point. A reader
auditing the table would have had to establish that nine times over, and the tenth might have
been a real gap.

So the tables are enforced rather than maintained by hand, every requirements doc's. This once
read the client's doc alone, and integration-core's table drifted unseen: by issue #26, three of
its rows named tests that did not exist.

Nothing here imports Home Assistant. Tests are found by reading `tests/`, `tests/ha/` included,
as text, so this runs anywhere.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
REQUIREMENTS_DIR = REPO_ROOT / "docs" / "requirements"
TESTS_DIR = Path(__file__).parent

# The docs known to carry a table, and the fewest rows each may have. Without these, a table that
# moved, or whose rows all stopped parsing, would leave the checks below nothing to check.
KNOWN_TABLES = {
    "2026-08-15-feature-htp1-client.md": 20,
    "2026-08-16-feature-integration-core.md": 20,
}

# | AC-01 | criterion text | `test_one`, `test_two` |
_AC_ROW = re.compile(r"^\|\s*(AC-\d+)\s*\|(.+?)\|(.+?)\|\s*$", re.M)
# Any table line that starts with an AC id, whether or not the pattern above can read it.
_AC_LINE = re.compile(r"^\|\s*AC-\d+.*$", re.M)
_TEST_NAME = re.compile(r"`(test_[a-z0-9_]+)`")
_DEF = re.compile(r"^\s*(?:async\s+)?def\s+(test_[a-z0-9_]+)", re.M)


def _requirements_docs() -> list[Path]:
    return sorted(REQUIREMENTS_DIR.glob("*.md"))


def _criteria(doc: Path) -> list[tuple[str, list[str]]]:
    text = doc.read_text(encoding="utf-8")
    return [(ac, _TEST_NAME.findall(tests)) for ac, _criterion, tests in _AC_ROW.findall(text)]


def _all_criteria() -> list[tuple[str, str, list[str]]]:
    """Every row of every requirements doc, as (doc name, AC id, the tests it names)."""
    return [(doc.name, ac, tests) for doc in _requirements_docs() for ac, tests in _criteria(doc)]


def _defined_tests() -> set[str]:
    """Every test defined under tests/, by parsing rather than by importing.

    Importing would drag in the Home Assistant-dependent modules this suite deliberately avoids.
    """
    names: set[str] = set()
    for path in TESTS_DIR.rglob("test_*.py"):
        names.update(_DEF.findall(path.read_text(encoding="utf-8")))
    return names


def test_the_doc_scanner_finds_every_known_doc():
    """A scanner that found no docs would make every check below pass vacuously."""
    found = {doc.name for doc in _requirements_docs()}
    assert set(KNOWN_TABLES) <= found, f"missing requirements docs: {set(KNOWN_TABLES) - found}"


@pytest.mark.parametrize(("name", "fewest"), sorted(KNOWN_TABLES.items()))
def test_each_known_doc_still_has_an_acceptance_table(name, fewest):
    criteria = _criteria(REQUIREMENTS_DIR / name)
    assert len(criteria) >= fewest, f"{name}: only found {len(criteria)} criteria; has it moved?"


def test_every_acceptance_row_is_read():
    """A row the pattern can't read is a row nothing checks, so none may slip past it."""
    unread = {}
    for doc in _requirements_docs():
        lines = _AC_LINE.findall(doc.read_text(encoding="utf-8"))
        if bad := [line for line in lines if not _AC_ROW.fullmatch(line)]:
            unread[doc.name] = bad
    assert not unread, f"these rows don't read as | AC-nn | criterion | tests |: {unread}"


def test_every_acceptance_criterion_names_at_least_one_test():
    unnamed = [f"{doc}: {ac}" for doc, ac, tests in _all_criteria() if not tests]
    assert not unnamed, f"these criteria name no test at all: {unnamed}"


def test_every_named_test_exists():
    """The guard that would have caught nine stale names at the end of M1, and three in M2."""
    defined = _defined_tests()
    missing = {
        f"{doc}: {ac}": [name for name in tests if name not in defined]
        for doc, ac, tests in _all_criteria()
        if any(name not in defined for name in tests)
    }
    assert not missing, (
        "a requirements doc names tests that do not exist — rename the doc, not the test, "
        f"if the behaviour is still covered: {missing}"
    )


def test_the_name_scanner_actually_finds_tests():
    """A scanner that found nothing would make the guard above pass vacuously.

    It has to read `tests/ha/` as well, where integration-core's tests live.
    """
    defined = _defined_tests()
    assert len(defined) > 150, f"only found {len(defined)} tests; the scanner is probably broken"
    assert "test_every_named_test_exists" in defined
    assert "test_setup_creates_the_entry_and_device" in defined, "tests/ha/ was not read"
