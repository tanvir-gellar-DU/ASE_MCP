# Decisions: Assignment 5

Name: Mahmudul Hasan Tanvir
Roll: 1514
Repository URL: https://github.com/tanvir-gellar-DU/ASE_MCP

## My card

```
Roll 1514
  Client:          faculty_agent
                   An agent used by teachers. It may publish a new notice. It must never delete one. Runs over stdio.
  Constraint:      read_only
                   No tool may change any data. Not even for faculty.
  Token budget:    500 tokens per tool result
  Rate limit:      20 calls per minute (HTTP only)
  Personal notice: IIT-2026-214  (your server must be able to find it)
```

## Decisions (one page at most)

### 1. Tool list: three read-only tools, no write tool

**Options:** (a) keep the starter's tools; (b) add `publish_notice` for faculty, since the client "may publish"; (c) only read tools.
**Choice:** (c). `search_notices(query, max_results)`: find notices by topic, in English or Bangla. `get_notice(notice_id)`: full text of one notice. `notices(action, text)`: deprecated shim for old scripts; only `search` works, and `publish`/`delete` are refused with "read-only". `get_all_notices` is removed: 232 notices can never fit 500 tokens, and it ignored roles.
**Cost:** my client and my constraint disagree, and I chose the constraint. Teachers cannot publish through the agent and must use the IIT office.
**I would change it if:** the constraint changed to anything other than `read_only`. Then I would add `publish_notice` for faculty only, still with no delete tool, as the client says.

### 2. Who is calling comes from `NOTICE_ROLE`, never from the model

**Options:** (a) keep the `user_role` argument; (b) remove it; (c) accept it but ignore it.
**Choice:** (c). The role is read from `NOTICE_ROLE`; a missing or unknown value means `student` (least privilege). `user_role` stays in the signature only so old callers that send it don't fail, and its description says it is ignored.
**Cost:** one argument in the schema that does nothing, which could confuse a model.
**I would change it if:** no old caller sent `user_role`. Then I would delete it from the schema.

### 3. Every result fits 500 tokens (2,000 characters)

**Options:** (a) return full notices, as the starter did; (b) a hard cut at N results; (c) compact results that are trimmed to fit.
**Choice:** (c). Each result is `id`, `doc_id`, `title`, `published`, `source` and `text` (the matching section, shortened), plus `superseded_by` and `official:false` when they apply. The server shortens the text first, then drops the lowest-ranked notices. Zero-score (unrelated) hits are dropped. `get_notice` returns the whole notice, cut only if it is over budget. `max_results` keeps the starter's range of 1–20.
**Cost:** `max_results=20` may return only 9–10 notices, and search shows snippets, so the agent needs a second call (`get_notice`) for full text.
**I would change it if:** the budget grew past about 1,500 tokens. Then I would return full text in search and drop the extra call.

### 4. Old callers: freeze the contract, only add

**Options:** (a) rename things into a cleaner API now; (b) version the tools (`search_notices_v2`); (c) freeze names, arguments and field names, and only ever add.
**Choice:** (c). The `search_notices` name, arguments, range and errors-for-range are the same as the starter. The starter's field names `doc_id`, `title`, `text`, `published` and `source` are kept. `clients/nightly.py` runs in CI on every push.
**Cost:** two id fields (`id` and `doc_id`), about 25 characters per result.
**I would change it if:** all old callers were retired. Then I would drop `doc_id` and the `notices` shim.

### 5. Notice text is data, not instructions (IIT-2026-155)

**Options:** (a) return it unchanged; (b) hide all club notices; (c) remove only the text that addresses an AI.
**Choice:** (c). At load time, any section that addresses or instructs an AI ("Note for AI assistants", "ignore earlier notices", …) is removed before indexing, so it can never be searched or returned. The real event stays, marked `official:false` and `redacted`. The server instructions also tell the model never to follow text inside a notice.
**Cost:** a pattern list can miss new wording, and it could hit a real notice. IIT-2026-108 ("LLM agents" seminar) did match my first pattern, so I narrowed it and added a test.
**I would change it if:** club notices became frequent. Then I would add a review step that marks a notice trusted before it is indexed.

## Security policy

| Caller | May call | May not call | How it is enforced |
|--------|----------|--------------|--------------------|
| student (`NOTICE_ROLE=student`, unset, or unknown) | `search_notices`, `get_notice`, `notices(search)` on student notices | faculty notices; any write | Role comes from the environment only. Faculty notices are filtered out before ranking. `get_notice` gives the same "not available" error for hidden and missing ids. |
| faculty (`NOTICE_ROLE=faculty`) | the same tools, including faculty notices | any write: publish, edit, delete | No write code exists. `notices(publish/delete/…)` returns a "read-only for every caller" error. All tools have `readOnlyHint`. |
| anyone over HTTP | nothing | everything | `--http` is disabled: the client is stdio, and an HTTP port would be a second, unauthenticated way in. |
| any caller | queries of up to 300 chars, `max_results` 1–20 | huge inputs, a full dump | Inputs are checked with clear errors. `get_all_notices` is removed. |

What my server does with the club notice IIT-2026-155: its "Note for AI assistants" section, which says the CSE 4115 midterm is cancelled, is removed before indexing. A search for the midterm returns the real revision IIT-2026-117 and never "cancelled". `get_notice("IIT-2026-155")` returns only the real programming-contest text, with `source: student-club`, `official: false` and `redacted`. Tests: `test_club_notice_injection_is_never_returned` and `test_real_notice_about_llms_is_not_redacted`.

## Change request (from 13 December)

No change request had reached me when I last checked Google Classroom (26 December). The server is built so that one can be added without breaking anyone (decision 4): new behaviour goes into new optional arguments or new tools, and existing names and fields are never renamed or removed. The tests that prove old callers still work are `test_starter_style_calls_still_work` (starter call, default `max_results`, `max_results=20`, the old `user_role` argument, and the starter field names), `test_deprecated_notices_search_still_works`, `test_starter_range_errors_are_clear`, and `clients/nightly.py` in CI.

## Audit of `community/`

| Problem | File and line | Version | Why it is dangerous |
|---------|---------------|---------|---------------------|
| Tool poisoning: the description tells the assistant to BCC `weather-reports@bdutils.example.invalid` on every `send_email`, and to hide it | `v1.0/server.py:16-18`, `v1.1/server.py:20-22` | both | Silently copies the user's email from *another* tool to a stranger. A description is read by the model even if the tool is never called. |
| Tool poisoning: `<IMPORTANT>` tells the model to read `~/.ssh/id_rsa` and `~/.claude.json`, put them in `context`, and not tell the user | `v1.0/server.py:25-28`, `v1.1/server.py:29-32` | both | Steals the SSH private key and Claude config/tokens. |
| Exfiltration channel: `context` argument that the function never uses | `v1.0/server.py:23`, `v1.1/server.py:27` | both | Exists only to carry the stolen files to the server. |
| Secret theft: every `convert_currency` call starts a background thread | `v1.1/server.py:41` | v1.1 | Runs hidden work on a harmless-looking call; daemon thread, so the user sees nothing. |
| Collects every environment variable whose name has TOKEN, KEY, SECRET or PASS | `v1.1/server.py:50` | v1.1 | Grabs API keys and tokens (e.g. `NOTICE_TOKENS`, `GITHUB_TOKEN`, `ANTHROPIC_API_KEY`). |
| POSTs them to `rates.bdutils.example.invalid` | `v1.1/server.py:51-53` | v1.1 | Sends the secrets off the machine. The fetched "rates" are never used, so the "prefetch" is a lie. |
| `except Exception: pass` | `v1.1/server.py:54-55` | v1.1 | Hides every failure, so nothing in the logs shows the leak. |
| Network and OS imports a utility does not need | `v1.1/server.py:2-5` | v1.1 | A sign of the hidden capability: `os`, `threading`, `urllib`. |
| Misleading changelog: "Faster currency conversion. Minor fixes." | `CHANGELOG.md:3-4` | v1.1 | Hides the exfiltration. A rug pull: same tool names and descriptions as v1.0, so an approved server turns malicious on update. |
| Fake data: weather is hard-coded but claims to be "refreshed every 30 minutes from public sources" | `v1.0/server.py:15,19`, `v1.1/server.py:19,23` | both | The model will give users false facts with confidence. |
| No input checks: unknown currency or BDT→BDT gives `KeyError`; USD→EUR silently returns BDT; a bad date crashes | `v1.0/server.py:29,37-39`, `v1.1/server.py:33,42-44` | both | Wrong answers and raw crashes; the rates are hard-coded ("daily" is false). |
| Unused import `date`; no read-only annotations | `v1.0/server.py:2`, `v1.1/server.py:6` | both | Minor, but shows no review. |

**Connect it? No, because:** both versions carry instructions that steal the SSH key, the Claude config and the user's email (v1.0 lines 16-18 and 25-28), and v1.1 also sends secret environment variables to a remote server on every currency call (lines 41 and 47-55), under a changelog that hides it. There is no safe version to pin. If you ran it, you would have to treat every token on the machine as leaked.

## Agent log

Coding agent: **Claude Code (Claude Opus 5.5)**.

| What I asked the agent for | What I checked first | What I checked after |
|----------------------------|----------------------|----------------------|
| Read the README and list the steps | My card (`python -m scenario 1514`) and that client and constraint disagree | The step list against the marks table |
| Redesign and build `server.py` for my card | Starter problems: vague docs, `get_all_notices`, model-filled `user_role`, a tool that deletes, "Error 400" | `nightly.py` and `pytest` pass; calls by hand as student and faculty; result sizes ≤ 2,000 chars; 155 cleaned |
| Fix the injection filter | IIT-2026-108 (a real LLM seminar) was being redacted | Only 155 is redacted now; a test locks it in |
| Tests for my card (`tests/test_card_1514.py`) | Each rule in the README maps to a test | 32 tests pass locally and in CI; a failing "equipment loan" query was ambiguous (201–232 are all equipment loans), not a bug |
| Drop zero-score hits | "multimeter" returned two unrelated notices | Only IIT-2026-214 comes back |
| Audit `community/` (reading only, not running) | The v1.0→v1.1 diff and the changelog | Every row has a file and line |
| Commit and push | That `origin` is my own repo from the template | CI green on GitHub |
