"""Operational rules that the tools enforce.

Values come from the most recently updated FAQ entries (F017, F016) and from
the shape of the action responses. Keeping them here makes the rules easy to
find and change.
"""

# FAQ F017 (updated 2026-09-01) supersedes F002: at least 12 hours' notice and
# up to 3 reschedules per student per calendar month.
RESCHEDULE_NOTICE_HOURS = 12
RESCHEDULES_PER_MONTH = 3

# Generous bounds that stop accidental giant payloads without constraining real use.
MAX_REASON_CHARS = 200
MAX_SUMMARY_CHARS = 4000
MAX_FEEDBACK_CHARS = 4000
