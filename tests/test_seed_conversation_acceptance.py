#!/usr/bin/env python3

"""

Seed conversation acceptance (segment-based seed picker).



Uses real buckets/cards when REVERIE_BUCKETS_DIR is unset (project buckets/).

No LLM required for seed injection / index / API checks.



Run:

  python -X utf8 tests/test_seed_conversation_acceptance.py

"""



from __future__ import annotations



import asyncio

import json

import os

import sys

from pathlib import Path



ROOT = Path(__file__).resolve().parents[1]
EMBER = ROOT / "Ember"
for _p in (EMBER, EMBER / "core", EMBER / "stores", EMBER / "routers", EMBER / "wander"):
    sys.path.insert(0, str(_p))
# Use project vault unless already isolated

if not os.environ.get("REVERIE_BUCKETS_DIR"):

    os.environ["REVERIE_BUCKETS_DIR"] = str(ROOT / "buckets")



import api

import dashboard_auth

from fastapi.testclient import TestClient



client = TestClient(api.app)

if not dashboard_auth.is_setup_needed(api.config):

    session = dashboard_auth.create_session(api.config)

    client.cookies.set(dashboard_auth.SESSION_COOKIE, session)

engine = api.chat_engine



passed = 0

failed = 0





def check(name: str, cond: bool, details: str = "") -> None:

    global passed, failed

    if cond:

        print(f"[PASS] {name}")

        if details:

            print(f"       {details}")

        passed += 1

    else:

        print(f"[FAIL] {name}")

        if details:

            print(f"       {details}")

        failed += 1





def ok_data(resp) -> dict:

    body = resp.json()

    assert body.get("success") is True, body

    return body.get("data") or {}





print("=" * 64)

print("SEED CONVERSATION ACCEPTANCE (SEGMENTS)")

print(f"buckets: {os.environ.get('REVERIE_BUCKETS_DIR')}")

print("=" * 64)



# --- Segments API ---

r = client.get("/api/memory-segments")

seg_payload = ok_data(r)

segments = seg_payload.get("segments") or []

check("GET /api/memory-segments", r.status_code == 200 and len(segments) >= 1, f"count={len(segments)}")



if not segments:

    print("\nNeed at least 1 memory segment in buckets/cards/ — aborting.")

    sys.exit(1)



sample_seg = segments[0]

seg_id = sample_seg["id"]

check(

    "Segment summary fields",

    bool(sample_seg.get("title")) and int(sample_seg.get("card_count") or 0) >= 1,

    f"title={sample_seg.get('title', '')[:40]} cards={sample_seg.get('card_count')}",

)



# Pick up to 2 segments for seeded conv

pick_segments = [s["id"] for s in segments[:2]]

r = client.post("/api/conversations", json={"segment_groups": pick_segments})

conv = ok_data(r)

conv_id = conv.get("id")

expanded_cards = conv.get("seeded_card_ids") or []

check(

    "POST seeded conversation (segments)",

    r.status_code == 200

    and conv.get("seeded_segment_groups") == pick_segments

    and conv.get("seed_injected_index") == 0

    and len(expanded_cards) >= len(pick_segments),

    f"id={conv_id} segments={len(pick_segments)} cards={len(expanded_cards)}",

)



r = client.get(f"/api/conversations/{conv_id}")

conv_reload = ok_data(r)

check(

    "GET conversation preserves seed fields",

    conv_reload.get("seeded_segment_groups") == pick_segments

    and conv_reload.get("seed_injected_index") == 0,

    f"index={conv_reload.get('seed_injected_index')}",

)



r = client.get("/api/conversations")

summaries = ok_data(r).get("conversations") or []

seed_summary = next((s for s in summaries if s.get("id") == conv_id), None)

check(

    "List summaries seed metadata",

    seed_summary is not None

    and seed_summary.get("seeded_segment_count") == len(pick_segments)

    and seed_summary.get("seed_phase_active") is True,

    str(seed_summary),

)





async def run_seed_injection_turns() -> tuple[int, bool]:

    """Simulate user turns: each call advances seed_injected_index, show_popup=False."""

    conv = await api.conversation_store.get(conv_id)

    popup_seen = False

    turns = 0

    while True:

        result = await engine._get_seed_injection(conv)

        if not result:

            break

        _ctx, _refs, meta = result

        if meta.get("show_popup"):

            popup_seen = True

        turns += 1

        conv = await api.conversation_store.get(conv_id)

        if not conv:

            break

    final_idx = int((conv or {}).get("seed_injected_index") or 0)

    return final_idx, popup_seen





final_index, popup_during_seed = asyncio.run(run_seed_injection_turns())

check(

    "Seed batches advance index to len(segments)",

    final_index >= len(pick_segments),

    f"final_index={final_index} expected>={len(pick_segments)}",

)

check(

    "Seed injection never sets show_popup",

    popup_during_seed is False,

    "show_popup stayed False during seed phase",

)



# After seed exhausted, reload should show seed_phase_active false in list

r = client.get("/api/conversations")

summaries = ok_data(r).get("conversations") or []

seed_summary = next((s for s in summaries if s.get("id") == conv_id), None)

check(

    "After seed exhausted: seed_phase_active=false",

    seed_summary is not None and seed_summary.get("seed_phase_active") is False,

    str(seed_summary),

)



# Cleanup test conversation

client.delete(f"/api/conversations/{conv_id}")



# --- Legacy card_ids still supported ---

r = client.get("/api/cards")

cards = ok_data(r).get("cards") or []

if len(cards) >= 2:

    pick_ids = [c["id"] for c in cards[:2]]

    r = client.post("/api/conversations", json={"card_ids": pick_ids})

    conv_legacy = ok_data(r)

    check(

        "POST seeded conversation (legacy card_ids)",

        conv_legacy.get("seeded_card_ids") == pick_ids

        and not conv_legacy.get("seeded_segment_groups"),

        f"id={conv_legacy.get('id')}",

    )

    client.delete(f"/api/conversations/{conv_legacy['id']}")



# --- Optional: one real message if LLM configured ---

llm_cfg = api.config.get("llm", {}) or {}

llm_ok = bool(str(llm_cfg.get("api_key") or "").strip()) or bool(os.environ.get("OPENAI_API_KEY"))

if llm_ok and pick_segments:

    print("\n--- Optional LLM stream check ---")

    r = client.post("/api/conversations", json={"segment_groups": pick_segments[:1]})

    conv2 = ok_data(r)

    conv2_id = conv2["id"]

    with client.stream(

        "POST",

        f"/api/conversations/{conv2_id}/messages",

        json={"content": "还记得我们聊过什么吗？", "show_thinking": False, "depth": "fast"},

    ) as stream:

        memory_events = []

        done = False

        for line in stream.iter_lines():

            if not line or not line.startswith("data: "):

                continue

            try:

                ev = json.loads(line[6:])

            except json.JSONDecodeError:

                continue

            if ev.get("type") == "memory":

                memory_events.append(ev)

            if ev.get("type") == "done":

                done = True

                break

        check(

            "First user message in seed phase: no memory SSE",

            done and len(memory_events) == 0,

            f"memory_events={len(memory_events)}",

        )

    client.delete(f"/api/conversations/{conv2_id}")

else:

    print("\n[SKIP] LLM stream check (no API key configured)")



print("=" * 64)

print(f"RESULT: {passed} passed, {failed} failed")

print("=" * 64)

sys.exit(1 if failed else 0)

