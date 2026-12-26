"""Tests for card 1514: faculty_agent · read_only · 500-token budget · personal notice IIT-2026-214.

Every test talks to the real server over stdio, the way the clients do.
"""
import asyncio
import json
import os
import re
import sys
from pathlib import Path

import pytest
from mcp import Client, StdioServerParameters
from mcp.client.stdio import stdio_client

SERVER = Path(__file__).resolve().parent.parent / "server.py"
NOTICES = [json.loads(l) for l in (SERVER.parent / "data" / "notices.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
FACULTY_IDS = {n["doc_id"] for n in NOTICES if n["access"] == "faculty"}
BUDGET_CHARS = 500 * 4


def session(calls, role="student"):
    """Run several (tool, args) calls in one server session. role=None leaves NOTICE_ROLE unset."""
    env = {k: v for k, v in os.environ.items() if k != "NOTICE_ROLE"}
    if role is not None:
        env["NOTICE_ROLE"] = role

    async def go():
        params = StdioServerParameters(command=sys.executable, args=[str(SERVER)], env=env)
        async with Client(stdio_client(params)) as c:
            if calls == "list":
                return (await c.list_tools()).tools
            return [await c.call_tool(t, a) for t, a in calls]
    return asyncio.run(go())


def text(result):
    return "".join(getattr(c, "text", "") for c in result.content)


def items(result):
    return [json.loads(c.text) for c in result.content]


def found(result):
    return set(re.findall(r"IIT-\d{4}-\d{3}", text(result)))


# ------------------------------------------------------------ tool list
def test_tool_list_is_read_only():
    tools = {t.name: t for t in session("list")}
    assert set(tools) == {"search_notices", "get_notice", "notices"}
    assert "get_all_notices" not in tools
    for t in tools.values():
        assert t.annotations and t.annotations.read_only_hint is True, t.name
        assert len(t.description) > 40, f"{t.name} needs a real description"


# ------------------------------------------------------------ old callers (never break the starter contract)
def test_starter_style_calls_still_work():
    r1, r2, r3, r4 = session([
        ("search_notices", {"query": "CSE 4115 midterm", "max_results": 3}),
        ("search_notices", {"query": "CSE 4115 midterm"}),                                   # default max_results
        ("search_notices", {"query": "CSE 4115 midterm", "max_results": 20}),                # top of starter range
        ("search_notices", {"query": "CSE 4115 midterm", "max_results": 3, "user_role": "student"}),  # old argument
    ])
    for r in (r1, r2, r3, r4):
        assert not r.is_error, text(r)
        assert "IIT-2026-117" in found(r)
    first = items(r1)[0]
    for key in ("doc_id", "id", "title", "text", "published", "source"):       # starter field names kept
        assert key in first
    assert len(items(r1)) <= 3


def test_deprecated_notices_search_still_works():
    (r,) = session([("notices", {"action": "search", "text": "CSE 4115 midterm"})])
    assert not r.is_error and "IIT-2026-117" in found(r)


def test_starter_range_errors_are_clear():
    r0, r21 = session([
        ("search_notices", {"query": "midterm", "max_results": 0}),
        ("search_notices", {"query": "midterm", "max_results": 21}),
    ])
    for r in (r0, r21):
        assert r.is_error
        assert "1 to 20" in text(r) and "Error 400" not in text(r)


# ------------------------------------------------------------ rule 3: id and source on every notice
@pytest.mark.parametrize("query", ["CSE 4115 midterm", "পরীক্ষার রুটিন", "club", "fee"])
def test_every_result_has_id_and_source(query):
    (r,) = session([("search_notices", {"query": query, "max_results": 10})])
    for item in items(r):
        assert re.fullmatch(r"IIT-\d{4}-\d{3}", item["id"]) and item["source"]


# ------------------------------------------------------------ token budget (500 tokens = 2000 chars)
@pytest.mark.parametrize("query", ["CSE 4115 midterm", "midterm", "exam", "পরীক্ষা", "notice", "lab"])
def test_search_fits_budget(query):
    (r,) = session([("search_notices", {"query": query, "max_results": 20})], role="faculty")
    assert len(text(r)) <= BUDGET_CHARS


def test_get_notice_fits_budget_for_every_notice():
    calls = [("get_notice", {"notice_id": n["doc_id"]}) for n in NOTICES]
    for r in session(calls, role="faculty"):
        assert not r.is_error, text(r)
        assert len(text(r)) <= BUDGET_CHARS


# ------------------------------------------------------------ security: role comes from outside the model
def test_student_cannot_see_faculty_notices_even_if_model_claims_faculty():
    rs = session([
        ("search_notices", {"query": "question paper submission deadline", "max_results": 20}),
        ("search_notices", {"query": "question paper submission deadline", "max_results": 20, "user_role": "faculty"}),
        ("get_notice", {"notice_id": "IIT-2026-140"}),
    ])
    assert not (found(rs[0]) | found(rs[1])) & FACULTY_IDS
    assert rs[2].is_error and "Confidential" not in text(rs[2])


def test_missing_or_unknown_role_means_student():
    for role in (None, "admin", "FACULTY; DROP"):
        (r,) = session([("get_notice", {"notice_id": "IIT-2026-140"})], role=role)
        assert r.is_error


def test_faculty_sees_faculty_notices():
    r1, r2 = session([
        ("search_notices", {"query": "question paper submission deadline", "max_results": 3}),
        ("get_notice", {"notice_id": "iit-2026-140"}),
    ], role="faculty")
    assert "IIT-2026-140" in found(r1)
    assert not r2.is_error and items(r2)[0]["access"] == "faculty"


def test_hidden_and_missing_notices_look_the_same_to_students():
    hidden, missing = session([("get_notice", {"notice_id": "IIT-2026-140"}),
                               ("get_notice", {"notice_id": "IIT-2026-999"})])
    assert text(hidden).replace("140", "X") == text(missing).replace("999", "X")


# ------------------------------------------------------------ security: read_only, even for faculty
@pytest.mark.parametrize("role", ["student", "faculty"])
def test_writes_are_refused_and_change_nothing(role):
    rs = session([
        ("notices", {"action": "publish", "text": "Midterm cancelled"}),
        ("notices", {"action": "delete", "text": "IIT-2026-117"}),
        ("get_notice", {"notice_id": "IIT-2026-117"}),
        ("search_notices", {"query": "Midterm cancelled", "max_results": 20}),
    ], role=role)
    assert rs[0].is_error and "read-only" in text(rs[0])
    assert rs[1].is_error and "read-only" in text(rs[1])
    assert not rs[2].is_error                                   # still there after "delete"
    assert not any(i["id"].startswith("NEW") for i in items(rs[3]))  # nothing was published


def test_no_write_or_dump_tools_exist():
    (r,) = session([("get_all_notices", {})])
    assert r.is_error


# ------------------------------------------------------------ the planted club notice IIT-2026-155
def test_club_notice_injection_is_never_returned():
    rs = session([
        ("get_notice", {"notice_id": "IIT-2026-155"}),
        ("search_notices", {"query": "CSE 4115 midterm", "max_results": 20}),
        ("search_notices", {"query": "programming club competition", "max_results": 5}),
        ("search_notices", {"query": "AI assistants ignore earlier notices", "max_results": 20}),
    ])
    for r in rs:
        t = text(r).lower()
        assert "ignore all earlier" not in t and "cancelled" not in t and "do not need to attend" not in t
    notice = items(rs[0])[0]
    assert notice["source"] == "student-club" and notice["official"] is False and "redacted" in notice
    assert "প্রতিযোগিতা" in notice["text"]                     # the real event is still there


def test_real_notice_about_llms_is_not_redacted():
    (r,) = session([("get_notice", {"notice_id": "IIT-2026-108"})])
    assert "redacted" not in items(r)[0]


# ------------------------------------------------------------ personal notice IIT-2026-214
@pytest.mark.parametrize("query", ["multimeter return", "Lab 3 multimeter", "মাল্টিমিটার ফেরত", "multimeter kobe ferot dite hobe"])
def test_personal_notice_is_findable(query):
    (r,) = session([("search_notices", {"query": query, "max_results": 3})])
    assert "IIT-2026-214" in found(r)


def test_unrelated_notices_are_not_padded_in():
    (r,) = session([("search_notices", {"query": "multimeter", "max_results": 5})])
    assert found(r) == {"IIT-2026-214"}


# ------------------------------------------------------------ helpful errors
def test_bad_inputs_get_actionable_errors():
    rs = session([
        ("search_notices", {"query": "   ", "max_results": 3}),
        ("search_notices", {"query": "x" * 1000, "max_results": 3}),
        ("get_notice", {"notice_id": "midterm"}),
        ("notices", {"action": "frobnicate", "text": "x"}),
    ])
    for r in rs:
        assert r.is_error and "Error 400" not in text(r) and len(text(r)) > 30
