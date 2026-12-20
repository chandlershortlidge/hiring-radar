#!/usr/bin/env python3
"""Deterministic guardrail linter for Hiring Radar (HIR-1260, Layer 1).

Fast (<1s), stdlib-only static checks that catch recurring failure classes before CI or review:

- HR001: Case-insensitive Python regexes in `app/` with unguarded short country tokens
  (`US`, `U.S.`, `USA`, `UK`) that match lowercase English prose ("contact us").
- HR002: Module import boundaries in `app/` — forbids importing `scripts`/`tools` and
  forbids top-level circular imports between `app/` modules.
- HR003: Raw `setTimeout(` calls in non-test `web/src/` files outside approved
  timer/debounce/retry helpers (or lines explicitly marked `// guardrail: allow HR003`).
- HR004: SQLite non-atomic check-then-write against rate-limit or shared-count tables
  (`rate_limit`, `sign_in_limit`, `shared_counts`, `email_limit`) without `BEGIN IMMEDIATE`.

Usage:
    python3 scripts/guardrail_lint.py
    python3 scripts/guardrail_lint.py --paths app/geo.py web/src/JobList.jsx
    python3 scripts/guardrail_lint.py --json
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# HR001: short country/acronym tokens that collide with common lowercase words when re.I is set.
_SHORT_COUNTRY_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9_])(?:USA|US|U\\?\.S\\?\.|UK)(?![A-Za-z0-9_])")
_INLINE_FLAG_GROUP_RE = re.compile(r"^\(\?([aiLmsux]*)(?:-([imsx]+))?:")
_INLINE_GLOBAL_FLAG_RE = re.compile(r"^\(\?([aiLmsux]*)(?:-([imsx]+))?\)")

# HR002: packages that `app/` may never import.
_FORBIDDEN_APP_IMPORTS = frozenset({"scripts", "tools"})

# HR003: approved frontend helper modules that legitimately own retry/debounce timers.
HR003_ALLOWLIST_FILES = frozenset(
    {
        "web/src/accountSync.js",
        "web/src/api.js",
    }
)
_SET_TIMEOUT_RE = re.compile(r"\bsetTimeout\s*\(")
_TEST_JS_RE = re.compile(r"\.(?:test|spec)\.[jt]sx?$")

# HR004: SQLite tables whose check-then-write paths require BEGIN IMMEDIATE.
HR004_TABLES = (
    "rate_limit",
    "sign_in_limit",
    "shared_counts",
    "email_limit",
    "bucket",
    "sent",
    "login_address",
    "login_token",
    "sentry_hook_issue",
    "sentry_hook_state",
)
_HR004_TABLE_RE = re.compile(
    r"\b(?:FROM|INTO|UPDATE)\s+(?:\w+\.)?(" + "|".join(HR004_TABLES) + r")\b",
    re.IGNORECASE,
)
_SQL_SELECT_RE = re.compile(r"\bSELECT\b", re.IGNORECASE)
_SQL_WRITE_RE = re.compile(r"\b(?:INSERT|UPDATE|REPLACE)\b", re.IGNORECASE)
_BEGIN_IMMEDIATE_RE = re.compile(r"\bBEGIN\s+IMMEDIATE\b", re.IGNORECASE)


@dataclass(frozen=True)
class Finding:
    rule: str
    path: str
    line: int
    message: str
    fix: str

    def format_text(self) -> str:
        return f"{self.rule} {self.path}:{self.line} — {self.message}\n  Fix: {self.fix}"


def _rel_posix(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _has_allow_comment(lines: list[str], start_line: int, end_line: int, rule: str) -> bool:
    """True when `guardrail: allow <rule>` appears on the span or the line directly above it."""
    lo = max(1, start_line - 1)
    hi = min(len(lines), end_line)
    marker = f"guardrail: allow {rule}"
    for lineno in range(lo, hi + 1):
        if marker in lines[lineno - 1]:
            return True
    return False


# --- HR001: Case-insensitive short country tokens in Python regexes -------------------------


def _is_re_compile_call(node: ast.Call) -> bool:
    fn = node.func
    return (
        isinstance(fn, ast.Attribute)
        and fn.attr == "compile"
        and isinstance(fn.value, ast.Name)
        and fn.value.id == "re"
    )


def _has_ignorecase_flag(node: ast.Call) -> bool:
    flag_exprs: list[ast.AST] = list(node.args[1:])
    for kw in node.keywords:
        if kw.arg == "flags":
            flag_exprs.append(kw.value)
    for expr in flag_exprs:
        for sub in ast.walk(expr):
            if isinstance(sub, ast.Attribute) and sub.attr in ("I", "IGNORECASE"):
                return True
            if isinstance(sub, ast.Name) and sub.id in ("I", "IGNORECASE"):
                return True
    return False


def _extract_literal_pattern(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _extract_literal_pattern(node.left)
        right = _extract_literal_pattern(node.right)
        if left is not None and right is not None:
            return left + right
    return None


def unguarded_short_country_tokens(pattern: str) -> list[str]:
    """Return short country tokens (`US`, `U.S.`, `USA`, `UK`) outside `(?-i:...)` spans."""
    # Track case-sensitivity state per parenthesis nesting level: True means ignorecase is active.
    stack: list[bool] = [True]
    in_char_class = False
    exposed_chunks: list[str] = []
    cur_chunk: list[str] = []

    def flush() -> None:
        if cur_chunk:
            exposed_chunks.append("".join(cur_chunk))
            cur_chunk.clear()

    i = 0
    n = len(pattern)
    while i < n:
        ch = pattern[i]
        if ch == "\\" and i + 1 < n:
            if not in_char_class and stack[-1]:
                if pattern[i + 1] == ".":
                    cur_chunk.append(pattern[i : i + 2])
                else:
                    cur_chunk.append(" ")
            i += 2
            continue
        if in_char_class:
            if ch == "]":
                in_char_class = False
            i += 1
            continue
        if ch == "[":
            flush()
            in_char_class = True
            i += 1
            continue
        if ch == "(":
            m_global = _INLINE_GLOBAL_FLAG_RE.match(pattern[i:])
            if m_global:
                flush()
                pos_flags, neg_flags = m_global.group(1) or "", m_global.group(2) or ""
                if "i" in neg_flags:
                    stack[-1] = False
                elif "i" in pos_flags:
                    stack[-1] = True
                i += m_global.end()
                continue
            m_group = _INLINE_FLAG_GROUP_RE.match(pattern[i:])
            if m_group:
                flush()
                pos_flags, neg_flags = m_group.group(1) or "", m_group.group(2) or ""
                next_ic = stack[-1]
                if "i" in neg_flags:
                    next_ic = False
                elif "i" in pos_flags:
                    next_ic = True
                stack.append(next_ic)
                i += m_group.end()
                continue
            flush()
            stack.append(stack[-1])
            i += 1
            continue
        if ch == ")":
            flush()
            if len(stack) > 1:
                stack.pop()
            i += 1
            continue
        if stack[-1]:
            cur_chunk.append(ch)
        i += 1
    flush()

    found: list[str] = []
    seen: set[str] = set()
    for chunk in exposed_chunks:
        for m in _SHORT_COUNTRY_TOKEN_RE.finditer(chunk):
            tok = m.group(0)
            if tok not in seen:
                seen.add(tok)
                found.append(tok)
    return found


def _parse_py_cached(
    path: Path, cache: dict[Path, tuple[str, list[str], ast.Module | None]] | None
) -> tuple[str, list[str], ast.Module | None]:
    if cache is not None and path in cache:
        return cache[path]
    src = path.read_text(encoding="utf-8")
    lines = src.splitlines()
    try:
        tree: ast.Module | None = ast.parse(src, str(path))
    except SyntaxError:
        tree = None
    result = (src, lines, tree)
    if cache is not None:
        cache[path] = result
    return result


def check_hr001(
    py_files: list[Path],
    root: Path,
    cache: dict[Path, tuple[str, list[str], ast.Module | None]] | None = None,
) -> list[Finding]:
    findings: list[Finding] = []
    for path in py_files:
        rel = _rel_posix(path, root)
        if not rel.startswith("app/"):
            continue
        _, lines, tree = _parse_py_cached(path, cache)
        if tree is None:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not _is_re_compile_call(node):
                continue
            if not node.args or not _has_ignorecase_flag(node):
                continue
            pat = _extract_literal_pattern(node.args[0])
            if not pat:
                continue
            tokens = unguarded_short_country_tokens(pat)
            if not tokens:
                continue
            end_line = getattr(node, "end_lineno", node.lineno) or node.lineno
            if _has_allow_comment(lines, node.lineno, end_line, "HR001"):
                continue
            tok_list = ", ".join(tokens)
            findings.append(
                Finding(
                    rule="HR001",
                    path=rel,
                    line=node.lineno,
                    message=(
                        f"Case-insensitive re.compile() contains unguarded short country token(s): "
                        f"{tok_list}"
                    ),
                    fix=(
                        "Wrap short country tokens in (?-i:...) (e.g. (?-i:US|U\\.S\\.|USA|UK)) "
                        'so lowercase English prose like "contact us" never matches, or add '
                        "`# guardrail: allow HR001: <reason>` if intentionally case-insensitive."
                    ),
                )
            )
    return findings


# --- HR002: Module import boundaries in `app/` ----------------------------------------------


def _module_name_for(path: Path, root: Path) -> str:
    rel = path.resolve().relative_to(root.resolve()).with_suffix("")
    mod = ".".join(rel.parts)
    if mod.endswith(".__init__"):
        mod = mod[: -len(".__init__")]
    return mod


def _is_type_checking_guard(test: ast.AST) -> bool:
    if isinstance(test, ast.Name) and test.id == "TYPE_CHECKING":
        return True
    if (
        isinstance(test, ast.Attribute)
        and test.attr == "TYPE_CHECKING"
        and isinstance(test.value, ast.Name)
        and test.value.id == "typing"
    ):
        return True
    return False


def _iter_top_level_imports(stmts: list[ast.stmt]) -> list[ast.Import | ast.ImportFrom]:
    out: list[ast.Import | ast.ImportFrom] = []
    for stmt in stmts:
        if isinstance(stmt, (ast.Import, ast.ImportFrom)):
            out.append(stmt)
        elif isinstance(stmt, ast.If):
            if _is_type_checking_guard(stmt.test):
                continue
            out.extend(_iter_top_level_imports(stmt.body))
            out.extend(_iter_top_level_imports(stmt.orelse))
        elif isinstance(stmt, ast.Try):
            out.extend(_iter_top_level_imports(stmt.body))
            for handler in stmt.handlers:
                out.extend(_iter_top_level_imports(handler.body))
            out.extend(_iter_top_level_imports(stmt.orelse))
            out.extend(_iter_top_level_imports(stmt.finalbody))
    return out


def _resolve_import_targets(
    node: ast.Import | ast.ImportFrom, mod: str, is_pkg: bool, known_modules: set[str]
) -> tuple[list[str], list[str]]:
    """Return (raw_top_level_pkgs, resolved_app_modules) for an import statement."""
    raw_pkgs: list[str] = []
    app_deps: list[str] = []
    if isinstance(node, ast.Import):
        for alias in node.names:
            name = alias.name
            raw_pkgs.append(name.split(".")[0])
            if name in known_modules:
                app_deps.append(name)
    else:
        base = node.module or ""
        if node.level:
            parts = mod.split(".")
            if not is_pkg:
                parts = parts[:-1]
            up = node.level - 1
            if up:
                parts = parts[:-up]
            full = ".".join(parts + ([base] if base else []))
        else:
            full = base
        if full:
            raw_pkgs.append(full.split(".")[0])
            if full in known_modules:
                app_deps.append(full)
        for alias in node.names:
            cand = f"{full}.{alias.name}" if full else alias.name
            if cand in known_modules:
                app_deps.append(cand)
    return raw_pkgs, app_deps


def check_hr002(
    root: Path,
    filter_paths: set[str] | None = None,
    cache: dict[Path, tuple[str, list[str], ast.Module | None]] | None = None,
) -> list[Finding]:
    app_dir = root / "app"
    if not app_dir.is_dir():
        return []
    all_app_files = sorted(app_dir.rglob("*.py"))
    modules: dict[str, Path] = {}
    for p in all_app_files:
        modules[_module_name_for(p, root)] = p
    known = set(modules)

    findings: list[Finding] = []
    # graph[u][v] = earliest line number in u importing v
    graph: dict[str, dict[str, int]] = {m: {} for m in modules}

    for mod, path in sorted(modules.items()):
        rel = _rel_posix(path, root)
        _, lines, tree = _parse_py_cached(path, cache)
        if tree is None:
            continue
        is_pkg = path.name == "__init__.py"

        # 1. Check all imports (top-level and nested) for forbidden `scripts`/`tools` imports.
        if filter_paths is None or rel in filter_paths:
            for node in ast.walk(tree):
                if not isinstance(node, (ast.Import, ast.ImportFrom)):
                    continue
                raw_pkgs, _ = _resolve_import_targets(node, mod, is_pkg, known)
                bad = sorted(set(raw_pkgs) & _FORBIDDEN_APP_IMPORTS)
                if bad and not _has_allow_comment(lines, node.lineno, node.lineno, "HR002"):
                    findings.append(
                        Finding(
                            rule="HR002",
                            path=rel,
                            line=node.lineno,
                            message=(
                                f"app/ module `{mod}` imports forbidden package(s): "
                                f"{', '.join(bad)}"
                            ),
                            fix=(
                                "Move shared runtime logic into `app/` instead of importing from "
                                "`scripts/` or `tools/`."
                            ),
                        )
                    )

        # 2. Build top-level import graph for cycle detection.
        for node in _iter_top_level_imports(tree.body):
            if _has_allow_comment(lines, node.lineno, node.lineno, "HR002"):
                continue
            _, app_deps = _resolve_import_targets(node, mod, is_pkg, known)
            for dep in app_deps:
                if dep != mod:
                    graph[mod].setdefault(dep, node.lineno)

    # 3. Deterministic DFS cycle detection.
    white, gray, black = 0, 1, 2
    color = {m: white for m in graph}
    stack: list[str] = []
    seen_cycles: set[tuple[str, ...]] = set()

    def dfs(u: str) -> None:
        color[u] = gray
        stack.append(u)
        for v in sorted(graph[u]):
            if color[v] == gray:
                idx = stack.index(v)
                cyc = stack[idx:]
                # Rotate cycle to start at lexicographically smallest module for deduplication.
                min_i = min(range(len(cyc)), key=lambda i: cyc[i])
                norm = tuple(cyc[min_i:] + cyc[:min_i])
                if norm not in seen_cycles:
                    seen_cycles.add(norm)
                    cycle_paths = {_rel_posix(modules[m], root) for m in norm}
                    if filter_paths is None or bool(cycle_paths & filter_paths):
                        first = norm[0]
                        nxt = norm[1] if len(norm) > 1 else norm[0]
                        lineno = graph[first].get(nxt, 1)
                        chain = " -> ".join([*norm, norm[0]])
                        findings.append(
                            Finding(
                                rule="HR002",
                                path=_rel_posix(modules[first], root),
                                line=lineno,
                                message=f"Top-level circular import in app/: {chain}",
                                fix=(
                                    "Break the cycle by extracting shared types/helpers into a "
                                    "lower-level module or deferring one import inside a function "
                                    "(or under `if TYPE_CHECKING:`)."
                                ),
                            )
                        )
            elif color[v] == white:
                dfs(v)
        stack.pop()
        color[u] = black

    for m in sorted(graph):
        if color[m] == white:
            dfs(m)

    return findings


# --- HR003: Raw setTimeout workarounds in `web/src/` ----------------------------------------


def _strip_js_comments_for_line(line: str, in_block: bool) -> tuple[str, bool]:
    """Strip /* ... */ and // ... comments from a JS line, returning (code_only, in_block)."""
    out: list[str] = []
    i = 0
    n = len(line)
    in_str: str | None = None
    while i < n:
        ch = line[i]
        if in_block:
            if ch == "*" and i + 1 < n and line[i + 1] == "/":
                in_block = False
                i += 2
            else:
                i += 1
            continue
        if in_str is not None:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(line[i + 1])
                i += 2
                continue
            if ch == in_str:
                in_str = None
            i += 1
            continue
        if ch in ("'", '"', "`"):
            in_str = ch
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and line[i + 1] == "/":
            break
        if ch == "/" and i + 1 < n and line[i + 1] == "*":
            in_block = True
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out), in_block


def check_hr003(js_files: list[Path], root: Path) -> list[Finding]:
    findings: list[Finding] = []
    for path in js_files:
        rel = _rel_posix(path, root)
        if not rel.startswith("web/src/"):
            continue
        if _TEST_JS_RE.search(rel):
            continue
        if rel in HR003_ALLOWLIST_FILES:
            continue
        lines = path.read_text(encoding="utf-8").splitlines()
        in_block = False
        for lineno, raw_line in enumerate(lines, start=1):
            code, in_block = _strip_js_comments_for_line(raw_line, in_block)
            if not _SET_TIMEOUT_RE.search(code):
                continue
            if _has_allow_comment(lines, lineno, lineno, "HR003"):
                continue
            findings.append(
                Finding(
                    rule="HR003",
                    path=rel,
                    line=lineno,
                    message="Raw `setTimeout(` in product UI module outside approved helpers",
                    fix=(
                        "Drive UI transitions with declarative React state/effects or an approved "
                        "debounce/retry helper (`web/src/accountSync.js`, `web/src/api.js`). If a "
                        "genuine UI timer (toast/debounce/clipboard flash) is required, mark the "
                        "line with `// guardrail: allow HR003: <reason>`."
                    ),
                )
            )
    return findings


# --- HR004: SQLite non-atomic counter/rate-limit check-then-write ---------------------------


def _collect_scope_strings_and_calls(
    body: list[ast.stmt],
) -> tuple[list[tuple[int, str]], set[str]]:
    """Collect (lineno, string_value) and called function names in a scope without nested defs."""
    strings: list[tuple[int, str]] = []
    calls: set[str] = set()

    def visit(node: ast.AST) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            return
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            strings.append((getattr(node, "lineno", 1), node.value))
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                calls.add(node.func.id)
            elif isinstance(node.func, ast.Attribute):
                calls.add(node.func.attr)
        for child in ast.iter_child_nodes(node):
            visit(child)

    for stmt in body:
        visit(stmt)
    return strings, calls


def _iter_scopes(tree: ast.Module) -> list[tuple[str, int, list[ast.stmt]]]:
    """Return (scope_name, start_line, body_stmts) for module body and all functions/methods."""
    scopes: list[tuple[str, int, list[ast.stmt]]] = [("<module>", 1, tree.body)]

    def walk_defs(stmts: list[ast.stmt]) -> None:
        for stmt in stmts:
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                scopes.append((stmt.name, stmt.lineno, stmt.body))
                walk_defs(stmt.body)
            elif isinstance(stmt, ast.ClassDef):
                walk_defs(stmt.body)

    walk_defs(tree.body)
    return scopes


def check_hr004(
    py_files: list[Path],
    root: Path,
    cache: dict[Path, tuple[str, list[str], ast.Module | None]] | None = None,
) -> list[Finding]:
    findings: list[Finding] = []
    for path in py_files:
        rel = _rel_posix(path, root)
        if not rel.startswith("app/"):
            continue
        src, lines, tree = _parse_py_cached(path, cache)
        if tree is None or not _HR004_TABLE_RE.search(src):
            continue

        scopes = _iter_scopes(tree)
        scope_data = {
            (name, start): _collect_scope_strings_and_calls(body) for name, start, body in scopes
        }
        # Local helpers that start a BEGIN IMMEDIATE transaction (e.g. context managers).
        immediate_helpers = {
            name
            for (name, _), (strings, _) in scope_data.items()
            if name != "<module>" and any(_BEGIN_IMMEDIATE_RE.search(s) for _, s in strings)
        }

        for name, start_line, body in scopes:
            strings, calls = scope_data[(name, start_line)]
            if not strings:
                continue
            touches_table = False
            has_select = False
            write_line: int | None = None
            has_begin_immediate = False

            for lineno, text in strings:
                if _BEGIN_IMMEDIATE_RE.search(text):
                    has_begin_immediate = True
                is_sql = bool(_SQL_SELECT_RE.search(text) or _SQL_WRITE_RE.search(text))
                if is_sql and _HR004_TABLE_RE.search(text):
                    touches_table = True
                if _SQL_SELECT_RE.search(text):
                    has_select = True
                if _SQL_WRITE_RE.search(text) and _HR004_TABLE_RE.search(text):
                    if write_line is None:
                        write_line = lineno

            if not (touches_table and has_select and write_line is not None):
                continue
            if has_begin_immediate or bool(calls & immediate_helpers):
                continue
            header_end = getattr(body[0], "lineno", start_line) if body else start_line
            if _has_allow_comment(lines, start_line, header_end, "HR004") or _has_allow_comment(
                lines, write_line, write_line, "HR004"
            ):
                continue

            tables = sorted(
                {m.group(1).lower() for _, s in strings for m in _HR004_TABLE_RE.finditer(s)}
            )
            findings.append(
                Finding(
                    rule="HR004",
                    path=rel,
                    line=write_line,
                    message=(
                        f"SQLite check-then-write on {', '.join(tables)} in `{name}` without "
                        "`BEGIN IMMEDIATE`"
                    ),
                    fix=(
                        "Wrap the read + write sequence in `conn.execute('BEGIN IMMEDIATE')` ... "
                        "`COMMIT`/`ROLLBACK` so concurrent requests cannot race on the counter, "
                        "or add `# guardrail: allow HR004: <reason>` if atomic by construction."
                    ),
                )
            )
    return findings


# --- Orchestration & CLI --------------------------------------------------------------------


def lint_repo(root: Path = ROOT, paths: list[Path] | None = None) -> list[Finding]:
    root = root.resolve()
    if paths is not None:
        resolved = [(p if p.is_absolute() else (root / p)).resolve() for p in paths]
        existing = [p for p in resolved if p.is_file()]
        py_files = [p for p in existing if p.suffix == ".py"]
        js_files = [p for p in existing if p.suffix in (".js", ".jsx")]
        filter_rel = {_rel_posix(p, root) for p in existing}
    else:
        app_dir = root / "app"
        web_src = root / "web" / "src"
        py_files = sorted(app_dir.rglob("*.py")) if app_dir.is_dir() else []
        js_files = (
            sorted(p for p in web_src.rglob("*") if p.suffix in (".js", ".jsx"))
            if web_src.is_dir()
            else []
        )
        filter_rel = None

    cache: dict[Path, tuple[str, list[str], ast.Module | None]] = {}
    findings: list[Finding] = []
    findings.extend(check_hr001(py_files, root, cache=cache))
    findings.extend(check_hr002(root, filter_paths=filter_rel, cache=cache))
    findings.extend(check_hr003(js_files, root))
    findings.extend(check_hr004(py_files, root, cache=cache))
    findings.sort(key=lambda f: (f.path, f.line, f.rule))
    return findings


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Hiring Radar deterministic guardrail linter.")
    ap.add_argument(
        "--paths",
        nargs="*",
        default=None,
        help="Optional list of files to lint (default: scan entire repository).",
    )
    ap.add_argument(
        "--root",
        type=Path,
        default=ROOT,
        help="Repository root directory (default: parent of scripts/).",
    )
    ap.add_argument(
        "--json",
        action="store_true",
        help="Emit findings as JSON.",
    )
    args = ap.parse_args(argv)
    path_list = [Path(p) for p in args.paths] if args.paths else None
    findings = lint_repo(root=args.root, paths=path_list)

    if args.json:
        print(json.dumps([asdict(f) for f in findings], indent=2))
    elif findings:
        for f in findings:
            print(f.format_text())
        print(f"\nguardrail_lint: {len(findings)} violation(s) found.", file=sys.stderr)
    else:
        print("guardrail_lint: 0 violations (HR001-HR004 clean).")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
