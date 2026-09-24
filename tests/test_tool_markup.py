#!/usr/bin/env python3
"""DSML tool markup parse + file tool path aliases."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EMBER = ROOT / "Ember"
for p in (EMBER, EMBER / "core"):
    sys.path.insert(0, str(p))

passed = failed = 0


def check(name, cond, details=""):
    global passed, failed
    if cond:
        print(f"[PASS] {name}")
        passed += 1
    else:
        print(f"[FAIL] {name}")
        if details:
            print(f"       {details}")
        failed += 1


def main():
    from tool_markup import looks_like_tool_markup, parse_tool_markup, strip_tool_markup
    from file_workspace import coerce_path_arg, coerce_content_arg, parse_tool_args

    sample = (
        '<｜｜DSML｜｜tool_calls> <｜｜DSML｜｜invoke name="file_read"> '
        '<｜｜DSML｜｜parameter name="path" string="true">core/project_store.py'
        '</｜｜DSML｜｜parameter> </｜｜DSML｜｜invoke> '
        '<｜｜DSML｜｜invoke name="file_list"> '
        '<｜｜DSML｜｜parameter name="path" string="true">_tmp_tm_test'
        '</｜｜DSML｜｜parameter> </｜｜DSML｜｜invoke> '
        '</｜｜DSML｜｜tool_calls>'
    )
    check("detects dsml", looks_like_tool_markup(sample))
    calls = parse_tool_markup(sample)
    check("parsed two calls", len(calls) == 2, str(calls))
    check("first is file_read", calls[0]["name"] == "file_read" if calls else False, str(calls))
    check(
        "first path",
        (calls[0]["arguments"].get("path") == "core/project_store.py") if calls else False,
        str(calls),
    )
    check(
        "second list path",
        (calls[1]["arguments"].get("path") == "_tmp_tm_test") if len(calls) > 1 else False,
        str(calls),
    )
    stripped = strip_tool_markup(sample)
    check("strip removes dsml tag", "DSML" not in stripped.upper(), stripped)

    check("alias file_path", coerce_path_arg({"file_path": "notes.md"}) == "notes.md")
    check("alias filename", coerce_path_arg({"filename": "a.py"}) == "a.py")
    check("content alias text", coerce_content_arg({"text": "hi"}) == "hi")
    parsed = parse_tool_args('{"file_path": "x.md", "content": "z"}')
    check("parse json file_path", coerce_path_arg(parsed) == "x.md", str(parsed))
    broken = parse_tool_args('{"path": "core/foo.py", "content": "partial')
    check("truncated json still gets path", coerce_path_arg(broken) == "core/foo.py", str(broken))

    print("=" * 64)
    print(f"Results: {passed} passed, {failed} failed")
    print("=" * 64)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
