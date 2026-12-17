#!/usr/bin/env python3
"""Verify one-to-one correspondence between docs/env-vars.md and Settings fields.

Reads the variable inventory table from docs/env-vars.md, extracts the
``APP_*`` variable names in the first column, and compares them with the
environment variable names derived from ``Settings.model_fields``
(``APP_`` + upper-cased field name). Also checks that the "Sensitive" column
agrees with which fields are ``SecretStr``.

Usage: python scripts/check_env_docs.py [docs/env-vars.md]
Exit code 0 only when every check passes.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import Settings, env_var_names, sensitive_env_var_names  # noqa: E402

ROW_NAME_RE = re.compile(r"^`(APP_[A-Z0-9_]+)`$")
COLUMNS = 8  # Variable | Meaning | Example | dev | test | prod | Sensitive | Source


def parse_docs(docs_path: Path) -> tuple[dict[str, list[str]], list[str]]:
    rows: dict[str, list[str]] = {}
    duplicates: list[str] = []
    for line in docs_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if len(cells) != COLUMNS:
            continue
        match = ROW_NAME_RE.match(cells[0])
        if not match:
            continue
        name = match.group(1)
        if name in rows:
            duplicates.append(name)
        rows[name] = cells
    return rows, duplicates


def check(docs_path: Path | None = None) -> tuple[bool, list[str]]:
    docs_path = Path(docs_path) if docs_path else ROOT / "docs" / "env-vars.md"
    expected = set(env_var_names())
    expected_sensitive = set(sensitive_env_var_names())
    report: list[str] = []
    ok = True

    report.append(
        f"[INFO] Settings fields: {len(expected)} -> {', '.join(env_var_names())}"
    )

    if not docs_path.exists():
        return False, [f"[FAIL] docs file not found: {docs_path}"]

    rows, duplicates = parse_docs(docs_path)
    documented = set(rows)
    report.append(f"[INFO] documented rows in {docs_path.name}: {len(documented)}")

    missing = sorted(expected - documented)
    extra = sorted(documented - expected)

    if missing:
        ok = False
        report.append(f"[FAIL] MISSING from docs: {', '.join(missing)}")
    else:
        report.append("[PASS] every Settings field is documented (no missing rows)")

    if extra:
        ok = False
        report.append(f"[FAIL] DOC-ONLY variables (not a Settings field): {', '.join(extra)}")
    else:
        report.append("[PASS] every documented variable maps to a Settings field (no extra rows)")

    if duplicates:
        ok = False
        report.append(f"[FAIL] DUPLICATE rows: {', '.join(sorted(set(duplicates)))}")
    else:
        report.append("[PASS] no duplicate rows")

    if documented == expected and len(documented) == len(expected):
        report.append(
            f"[PASS] one-to-one correspondence: {len(expected)} Settings fields == "
            f"{len(documented)} documented variables"
        )
    else:
        ok = False
        report.append(
            f"[FAIL] correspondence broken: {len(expected)} fields vs {len(documented)} documented"
        )

    mismatch: list[str] = []
    for name in sorted(documented & expected):
        flag = rows[name][6].strip().lower()
        doc_sensitive = flag.startswith("yes")
        if doc_sensitive != (name in expected_sensitive):
            mismatch.append(
                f"{name} (docs Sensitive={rows[name][6]!r}, Settings SecretStr={name in expected_sensitive})"
            )
    if mismatch:
        ok = False
        report.append("[FAIL] Sensitive column mismatch: " + "; ".join(mismatch))
    else:
        report.append(
            "[PASS] Sensitive column matches SecretStr fields: "
            + ", ".join(sorted(expected_sensitive))
        )

    report.append("RESULT: PASS" if ok else "RESULT: FAIL")
    return ok, report


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    ok, report = check(Path(args[0]) if args else None)
    for line in report:
        print(line)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
