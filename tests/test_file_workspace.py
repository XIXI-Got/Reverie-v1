#!/usr/bin/env python3
"""P1: FileWorkspace sandbox isolation + snapshot restore + project scope."""
import os
import sys
import json
import tempfile
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EMBER = ROOT / "Ember"
for p in (EMBER, EMBER / "core", EMBER / "stores", EMBER / "routers"):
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
    tmp = tempfile.mkdtemp(prefix="ember_workspace_")
    buckets = os.path.join(tmp, "buckets")
    os.makedirs(buckets, exist_ok=True)
    cfg = {"buckets_dir": buckets}
    try:
        from project_store import ProjectStore
        from file_workspace import FileWorkspace, FileWorkspaceError
        from memory_scope import memory_in_project_scope, conversation_project_id

        store = ProjectStore(cfg)
        a_dir = os.path.join(tmp, "proj-a")
        b_dir = os.path.join(tmp, "proj-b")
        a = store.create("Alpha", path=a_dir)
        b = store.create("Beta", path=b_dir)
        check("create distinct ids", a["id"] != b["id"], f"{a['id']} {b['id']}")
        check("index lists both", {p["id"] for p in store.list_projects()} >= {a["id"], b["id"]})
        check("A root is specified dir", os.path.samefile(a["root"], a_dir), a.get("root"))
        check("B root is specified dir", os.path.samefile(b["root"], b_dir), b.get("root"))

        wa = FileWorkspace(a["id"], cfg)
        wb = FileWorkspace(b["id"], cfg)
        wa.write("notes.md", "secret-from-A")
        wb.write("notes.md", "secret-from-B")
        check("A file lives in specified dir", os.path.isfile(os.path.join(a_dir, "notes.md")))

        check("A reads own file", "secret-from-A" in wa.read("notes.md"))
        check("B reads own file", "secret-from-B" in wb.read("notes.md"))
        check("A cannot see B content", "secret-from-B" not in wa.read("notes.md"))

        listing_a = wa.list(".")
        check("A list has notes.md", "notes.md" in listing_a)
        check("A list not empty-only", "secret-from-B" not in listing_a)

        escape_ok = False
        try:
            wa.read("../" + b["id"] + "/workspace/notes.md")
        except FileWorkspaceError:
            escape_ok = True
        check("reject parent traversal", escape_ok)

        abs_ok = False
        try:
            wa.read(str(Path(buckets) / "projects" / b["id"] / "workspace" / "notes.md"))
        except FileWorkspaceError:
            abs_ok = True
        check("reject absolute path", abs_ok)

        ext_ok = False
        try:
            wa.write("payload.exe", "xx")
        except FileWorkspaceError:
            ext_ok = True
        check("reject disallowed extension", ext_ok)

        wa.write("notes.md", "version-1")
        wa.write("notes.md", "version-2")
        check("overwrite current is v2", wa.read("notes.md") == "version-2")
        msg = wa.restore("notes.md")
        check("restore message", "回滚" in msg or "restore" in msg.lower())
        check("restore last snapshot", wa.read("notes.md") == "version-1")

        wa.mkdir("sub/dir")
        wa.write("sub/dir/ok.txt", "nested")
        check("nested write", wa.read("sub/dir/ok.txt") == "nested")

        conv_a = {"mode": "project", "project_id": a["id"]}
        conv_chat = {"mode": "chat"}
        check(
            "project conv id",
            conversation_project_id(conv_a) == a["id"],
        )
        check(
            "chat conv ignores pid",
            conversation_project_id({"mode": "chat", "project_id": a["id"]}) == "",
        )
        card_a = {"project_id": a["id"]}
        card_b = {"project_id": b["id"]}
        card_free = {"project_id": ""}
        check("A sees own card", memory_in_project_scope(card_a, conv_a))
        check("A cannot see B card", not memory_in_project_scope(card_b, conv_a))
        check("A cannot see unscoped card", not memory_in_project_scope(card_free, conv_a))
        check("chat sees unscoped", memory_in_project_scope(card_free, conv_chat))
        check("chat cannot see project card", not memory_in_project_scope(card_a, conv_chat))

        tool = wa.execute("file_list", {"path": ".", "recursive": True})
        check("tool list nested", "sub/dir/ok.txt" in tool)
        tool_fail = wa.execute("file_read", {"path": "../../x.md"})
        check("tool traversal returns error string", tool_fail.startswith("文件工具失败"))

        from project_store import resolve_project_root
        allowed = resolve_project_root(str(EMBER), cfg)
        check("allow Ember app as project root", os.path.samefile(allowed, str(EMBER)))
        wa.write("tune.py", "x = 1\n")
        check("allow writing python", wa.read("tune.py") == "x = 1\n")

        card_json = json.dumps({
            "id": "card_hint1",
            "schema_version": "memory-card-v1",
            "title": "t",
            "excerpt": "new body",
        }, ensure_ascii=False)
        hint_out = wa.write("buckets/cards/card_hint1.json", card_json)
        check("card write hints reindex", "reindex_card(card_id=card_hint1)" in hint_out)
        note_out = wa.write("notes2.md", "hello")
        check("non-card write has no reindex hint", "reindex_card" not in note_out)
        tpl = os.path.join(a_dir, "experiments", "_template.md")
        check("experiment template seeded", os.path.isfile(tpl))

        rel = store.create(path="rel-app")
        expected_rel = os.path.join(os.path.dirname(buckets), "workspaces", "rel-app")
        check(
            "relative path lands under workspaces",
            os.path.samefile(rel["root"], expected_rel),
            rel.get("root"),
        )

    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("=" * 64)
    print(f"Results: {passed} passed, {failed} failed")
    print("=" * 64)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
