# Alcovia assistant tool layer

Dependency-free Python 3 HTTP service for the eight tools. `data/` is loaded into memory and never modified.

## Run

    python app.py            # http://127.0.0.1:8000 (HOST / PORT env, or --host / --port)
    python -m pytest -q      # 241 tests

`GET /tools` serves model-readable tool definitions; `POST /tools/<name>` calls a tool; `POST /reset` reloads `data/` and empties the log. Successful actions append one JSON line to `actions_log.jsonl` beside `app.py` (`ACTIONS_LOG_PATH` overrides); refusals are not logged.

## Data findings and decisions

- **Access comes from the student record, never the request's claims:** parents through `student.parent_ids`, coaches through `student.coach_id`, teens only themselves. ST008 has two parents, P004 has two children with different coaches, and paused ST013 stays linked and visible as `"paused"`. A real id with the wrong role is `forbidden`. All checks live in `alcovia/auth.py`.
- **Sessions:** duplicate S057 is deduped by id. Times mix `+05:30` and `Z`; I compare instants and return IST. S007 (06:00Z today) is 11:30 IST, still upcoming. Upcoming = scheduled and after `meta.now`; past = started at or before now. Stale S006 is therefore past and, because its note confirms it happened, reported `completed`. Cancelled future S009 appears only with `status` omitted. `internal_note` is never returned (two are sensitive, one is a prompt injection); only `summary_for_family` is exposed, blanks as `null`.
- **Progress logs:** L006, L023 and L042 are `DD/MM/YYYY`, and L010 has lowercase `st003`; dates become ISO and ids upper case. L057 says a milestone is pending while the roadmap says done, so each tool reports its source and the descriptions warn against silently reconciling them.
- **Missing data is admitted:** ST015 has no roadmap, so `not_found`; no logs, so an empty list. Their existing S068 on 3 January is returned as recorded, but cannot be moved to another winter-break date.
- **FAQs:** conflicting duplicates F002/F017 (reschedule) and F003/F018 (refunds) are reduced to the newest answer, so stale rules never appear. Internal F020/F021 go only to coaches. Search is stemmed token overlap with phrase bonuses and a few synonyms (`alcovia/faq.py`).
- **Names:** ST011's `" aarav khanna"` is trimmed, whitespace-collapsed and title-cased; name search is case-insensitive and requires every word.

## Action rules (`alcovia/policy.py`, `alcovia/tools.py`)

- Only upcoming scheduled sessions move, only for a linked caller.
- 12 hours' notice; 3 successful reschedules per student per calendar month (failures do not count; reset clears them).
- New time must be future, different, outside 30 December-3 January inclusive IST, and not overlap another upcoming scheduled session for the same student or mentor (back-to-back allowed; cancelled sessions do not block).
- `new_datetime` needs an ISO 8601 offset; date-only, naive or unparseable values return `needs_clarification` so the model asks rather than guesses.
- `escalate_to_coach` routes to the student's own coach (`T-0001`...); `log_feedback` gives `FB-0001`...; nothing is sent to anyone.

## Tests

241 pytest checks: exact `sample_calls.json` replay over HTTP, every caller against every student for every tool, role spoofing, internal-note and contact leakage, timezone and date edges, 12-hour and winter-break boundaries, double-booking, monthly limit, reset, live-process startup and `GET /tools` checks.
