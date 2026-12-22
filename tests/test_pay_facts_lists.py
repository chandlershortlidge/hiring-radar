"""Currencies, pay periods and work modes must stay in sync across all five copies (HIR-796).

The values a job's facts can hold — currencies (USD, EUR, GBP, CHF), pay periods
(year, month, hour) and work modes (on_site, hybrid, remote) — are written out in five
places that do not import one another:

1. The live migrated SQLite schema (`job_facts` table `CHECK` constraints in
   `sqlite_master`, not the immutable `034_job_facts.sql` migration file).
2. The job-facts reader (`app/job_facts.py`: `WORK_MODES`, `CURRENCIES`, `PERIODS`).
3. The pay rules' currency maps and regex (`app/pay_text.py`: `CURRENCY`, `_CODE`,
   `_HOME_CURRENCY`).
4. The pay rules' period patterns (`app/pay_text.py`: `PERIOD_WORDS`).
5. The job page (`web/src/jobFacts.js`: `WORK_MODES`, `CURRENCY_SIGNS`, `PERIODS`).

If a value is added to the reader and missed in the database, every job with that value
fails to save its facts. If a period is missed on the job page, the Salary box shows the
bare amount with no period (a day rate would read like a yearly salary).

Modeled on `tests/test_frontend_lists.py` (HIR-203): reads the literal JS object
declarations, the live migrated SQL `CHECK` constraints and `_CODE` with strict parsers
that fail loudly if any list is renamed or stops being a plain literal.
"""

from collections.abc import Iterable
from pathlib import Path
import re

import pytest

from app import db, job_facts, pay_text

JOB_FACTS_JS = Path(__file__).resolve().parent.parent / "web" / "src" / "jobFacts.js"


def _job_facts_js() -> str:
    assert JOB_FACTS_JS.exists(), f"{JOB_FACTS_JS} is gone; this test is pointing at the wrong file"
    return JOB_FACTS_JS.read_text()


def js_keys(src: str, name: str, file: str = "jobFacts.js") -> tuple[str, ...]:
    """The keys of a flat JS object literal (`const <name> = { ... };`), in source order."""
    m = re.search(rf"\bconst {re.escape(name)}\s*=\s*\{{(.*?)\}}\s*;", src, re.S)
    assert m, f"no `const {name} = {{...}};` declaration found in {file} — was it renamed?"
    body = m.group(1)
    assert "{" not in body, f"{name} in {file} is nested; this reader only handles flat objects"
    assert "..." not in body and "[" not in body, (
        f"{name} in {file} uses spread or computed keys; "
        f"this reader only handles plain object literals"
    )
    keys = tuple(
        a or b or c
        for a, b, c in re.findall(r"""(?:"([^"]+)"|'([^']+)'|([A-Za-z_$][\w$]*))\s*:""", body)
    )
    assert keys, f"{name} in {file} parsed as no keys; it is no longer a flat object literal"
    return keys


def migrated_job_facts_ddl() -> str:
    """The live `CREATE TABLE job_facts (...)` DDL from a freshly migrated SQLite DB."""
    conn = db.connect(":memory:", setup_wal=False)
    try:
        db.migrate(conn)
        row = conn.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'job_facts'"
        ).fetchone()
    finally:
        conn.close()
    assert row and row["sql"], "job_facts table not found in migrated sqlite_master"
    return row["sql"]


def sql_check_values(ddl: str, column: str) -> tuple[str, ...]:
    """The quoted string values inside `CHECK (<column> IN (...))` in a table's DDL."""
    m = re.search(
        rf"CHECK\s*\(\s*\"?{re.escape(column)}\"?\s+IN\s*\(([^)]+)\)\s*\)",
        ddl,
        re.I | re.S,
    )
    assert m, (
        f"no `CHECK ({column} IN (...))` constraint found on job_facts — was it renamed or dropped?"
    )
    items = [part.strip() for part in m.group(1).split(",")]
    values = []
    for item in items:
        lit = re.fullmatch(r"'([^']*)'", item)
        assert lit, (
            f"job_facts CHECK constraint for {column} contains non-literal entry {item!r}; "
            f"this reader only handles plain quoted values"
        )
        values.append(lit.group(1))
    assert values, f"job_facts CHECK constraint for {column} parsed as empty"
    return tuple(values)


def pay_code_currencies(pattern: str, foreign: Iterable[str]) -> tuple[str, ...]:
    """The stored currency codes in `app/pay_text.py`'s `_CODE` alternation (excluding FOREIGN)."""
    assert isinstance(pattern, str), f"pay_text._CODE is no longer a regex string: {pattern!r}"
    m = re.fullmatch(r"\(\?:([A-Z]{3}(?:\|[A-Z]{3})*)\)", pattern)
    assert m, (
        f"pay_text._CODE ({pattern!r}) is no longer a plain `(?:CODE|...)` alternation; "
        f"update this reader"
    )
    codes = m.group(1).split("|")
    foreign_set = set(foreign)
    missing_foreign = sorted(foreign_set - set(codes))
    assert not missing_foreign, (
        f"pay_text._CODE is missing FOREIGN codes {missing_foreign}; "
        f"cannot separate stored currencies from foreign ones"
    )
    stored = tuple(c for c in codes if c not in foreign_set)
    assert stored, "pay_text._CODE parsed as no stored currencies"
    return stored


def check_list_sync(
    kind: str,
    expected_label: str,
    expected: Iterable[str],
    copies: dict[str, Iterable[str]],
) -> None:
    """Verify every copy matches `expected`; fail once naming every disagreeing copy and value."""
    expected_set = set(expected)
    assert expected_set, f"{expected_label} is empty"
    problems = []
    for copy_label, values in copies.items():
        actual = set(values)
        missing = sorted(expected_set - actual)
        extra = sorted(actual - expected_set)
        if missing:
            problems.append(f"  - {copy_label} is missing {missing}")
        if extra:
            problems.append(f"  - {copy_label} has extra {extra}")
    assert not problems, f"{kind} lists disagree with {expected_label}:\n" + "\n".join(problems)


def check_currencies(
    *,
    db_ddl: str | None = None,
    js_src: str | None = None,
    page_keys: Iterable[str] | None = None,
) -> None:
    ddl = db_ddl if db_ddl is not None else migrated_job_facts_ddl()
    src = js_src if js_src is not None else _job_facts_js()
    page = page_keys if page_keys is not None else js_keys(src, "CURRENCY_SIGNS")
    check_list_sync(
        "currency",
        "app/job_facts.py CURRENCIES",
        job_facts.CURRENCIES,
        {
            "database (job_facts.salary_currency CHECK)": sql_check_values(ddl, "salary_currency"),
            "job page (web/src/jobFacts.js CURRENCY_SIGNS)": page,
            "pay rules (app/pay_text.py CURRENCY)": pay_text.CURRENCY.values(),
            "pay rules (app/pay_text.py _CODE)": pay_code_currencies(
                pay_text._CODE, pay_text.FOREIGN
            ),
            "pay rules (app/pay_text.py _HOME_CURRENCY)": pay_text._HOME_CURRENCY.values(),
        },
    )


def check_periods(
    *,
    db_ddl: str | None = None,
    js_src: str | None = None,
    page_keys: Iterable[str] | None = None,
) -> None:
    ddl = db_ddl if db_ddl is not None else migrated_job_facts_ddl()
    src = js_src if js_src is not None else _job_facts_js()
    page = page_keys if page_keys is not None else js_keys(src, "PERIODS")
    period_words = [name for name, _ in pay_text.PERIOD_WORDS]
    assert period_words, "app/pay_text.py PERIOD_WORDS is empty"
    check_list_sync(
        "pay period",
        "app/job_facts.py PERIODS",
        job_facts.PERIODS,
        {
            "database (job_facts.salary_period CHECK)": sql_check_values(ddl, "salary_period"),
            "job page (web/src/jobFacts.js PERIODS)": page,
            "pay rules (app/pay_text.py PERIOD_WORDS)": period_words,
        },
    )


def check_work_modes(
    *,
    db_ddl: str | None = None,
    js_src: str | None = None,
    page_keys: Iterable[str] | None = None,
) -> None:
    ddl = db_ddl if db_ddl is not None else migrated_job_facts_ddl()
    src = js_src if js_src is not None else _job_facts_js()
    page = page_keys if page_keys is not None else js_keys(src, "WORK_MODES")
    check_list_sync(
        "work mode",
        "app/job_facts.py WORK_MODES",
        job_facts.WORK_MODES,
        {
            "database (job_facts.work_mode CHECK)": sql_check_values(ddl, "work_mode"),
            "job page (web/src/jobFacts.js WORK_MODES)": page,
        },
    )


@pytest.fixture(scope="module")
def job_facts_ddl() -> str:
    return migrated_job_facts_ddl()


def test_currencies_agree_across_all_copies(job_facts_ddl):
    check_currencies(db_ddl=job_facts_ddl)


def test_periods_agree_across_all_copies(job_facts_ddl):
    check_periods(db_ddl=job_facts_ddl)


def test_work_modes_agree_across_all_copies(job_facts_ddl):
    check_work_modes(db_ddl=job_facts_ddl)


def test_currency_added_to_job_facts_alone_fails_naming_db_and_job_page(monkeypatch, job_facts_ddl):
    monkeypatch.setattr(job_facts, "CURRENCIES", job_facts.CURRENCIES + ("CAD",))
    with pytest.raises(AssertionError) as exc_info:
        check_currencies(db_ddl=job_facts_ddl)
    msg = str(exc_info.value)
    assert "database (job_facts.salary_currency CHECK) is missing ['CAD']" in msg
    assert "job page (web/src/jobFacts.js CURRENCY_SIGNS) is missing ['CAD']" in msg
    assert "pay rules (app/pay_text.py CURRENCY) is missing ['CAD']" in msg
    assert "pay rules (app/pay_text.py _CODE) is missing ['CAD']" in msg
    assert "pay rules (app/pay_text.py _HOME_CURRENCY) is missing ['CAD']" in msg


def test_period_added_to_job_facts_alone_fails_naming_db_and_job_page(monkeypatch, job_facts_ddl):
    monkeypatch.setattr(job_facts, "PERIODS", job_facts.PERIODS + ("day",))
    with pytest.raises(AssertionError) as exc_info:
        check_periods(db_ddl=job_facts_ddl)
    msg = str(exc_info.value)
    assert "database (job_facts.salary_period CHECK) is missing ['day']" in msg
    assert "job page (web/src/jobFacts.js PERIODS) is missing ['day']" in msg
    assert "pay rules (app/pay_text.py PERIOD_WORDS) is missing ['day']" in msg


def test_work_mode_added_to_job_facts_alone_fails_naming_db_and_job_page(
    monkeypatch, job_facts_ddl
):
    monkeypatch.setattr(job_facts, "WORK_MODES", job_facts.WORK_MODES + ("flexible",))
    with pytest.raises(AssertionError) as exc_info:
        check_work_modes(db_ddl=job_facts_ddl)
    msg = str(exc_info.value)
    assert "database (job_facts.work_mode CHECK) is missing ['flexible']" in msg
    assert "job page (web/src/jobFacts.js WORK_MODES) is missing ['flexible']" in msg


@pytest.mark.parametrize(
    "check_fn, js_name, extra",
    [
        (check_currencies, "CURRENCY_SIGNS", "CAD"),
        (check_periods, "PERIODS", "day"),
        (check_work_modes, "WORK_MODES", "flexible"),
    ],
    ids=["currency", "period", "work_mode"],
)
def test_extra_key_on_job_page_alone_fails_by_name(job_facts_ddl, check_fn, js_name, extra):
    existing = js_keys(_job_facts_js(), js_name)
    with pytest.raises(AssertionError) as exc_info:
        check_fn(db_ddl=job_facts_ddl, page_keys=(*existing, extra))
    msg = str(exc_info.value)
    assert f"job page (web/src/jobFacts.js {js_name}) has extra ['{extra}']" in msg


def test_pay_rules_drift_fails_naming_the_pay_rules_copy(monkeypatch, job_facts_ddl):
    monkeypatch.setitem(pay_text._HOME_CURRENCY, "Canada", "CAD")
    with pytest.raises(AssertionError, match=r"pay_text\.py _HOME_CURRENCY.*has extra \['CAD'\]"):
        check_currencies(db_ddl=job_facts_ddl)

    monkeypatch.setattr(
        pay_text,
        "PERIOD_WORDS",
        tuple((n, rx) for n, rx in pay_text.PERIOD_WORDS if n != "hour"),
    )
    with pytest.raises(AssertionError, match=r"pay_text\.py PERIOD_WORDS.*is missing \['hour'\]"):
        check_periods(db_ddl=job_facts_ddl)


def test_js_reader_fails_loudly_when_declaration_is_missing_or_not_plain():
    src = _job_facts_js()
    with pytest.raises(AssertionError, match="no `const NOT_A_LIST"):
        js_keys(src, "NOT_A_LIST")
    with pytest.raises(AssertionError, match="no `const CURRENCY_SIGNS"):
        js_keys("const CURRENCY_SIGNS = buildSigns();", "CURRENCY_SIGNS")
    with pytest.raises(AssertionError, match="parsed as no keys"):
        js_keys("const CURRENCY_SIGNS = {};", "CURRENCY_SIGNS")
    with pytest.raises(AssertionError, match="is nested"):
        js_keys("const CURRENCY_SIGNS = { USD: { sign: '$' } };", "CURRENCY_SIGNS")
    with pytest.raises(AssertionError, match="spread or computed keys"):
        js_keys("const CURRENCY_SIGNS = { ...OTHER, USD: '$' };", "CURRENCY_SIGNS")
    with pytest.raises(AssertionError, match="spread or computed keys"):
        js_keys("const CURRENCY_SIGNS = { [code]: '$' };", "CURRENCY_SIGNS")


def test_sql_check_reader_fails_loudly_when_constraint_is_missing_or_not_plain():
    with pytest.raises(AssertionError, match=r"no `CHECK \(not_a_col IN"):
        sql_check_values("CREATE TABLE job_facts (id INTEGER);", "not_a_col")
    with pytest.raises(AssertionError, match="non-literal entry"):
        sql_check_values(
            "CREATE TABLE job_facts (salary_period TEXT CHECK (salary_period IN (1, 2)));",
            "salary_period",
        )


def test_pay_code_reader_fails_loudly_when_regex_is_no_longer_a_plain_list():
    with pytest.raises(AssertionError, match="no longer a plain"):
        pay_code_currencies(r"[A-Z]{3}", pay_text.FOREIGN)
    with pytest.raises(AssertionError, match="parsed as no stored currencies"):
        pay_code_currencies(r"(?:" + "|".join(pay_text.FOREIGN) + r")", pay_text.FOREIGN)
