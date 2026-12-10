"""Non-functional standard checks added to stories, next to the functional conditions (used by the Test Designer).

Only checks a tester can run with a web browser and its developer tools: no load, scanning or penetration tools.
Which ones apply is decided from the story text, so an API-only story is not asked about keyboard access."""
from __future__ import annotations

import re

NON_FUNCTIONAL = ("usability", "accessibility", "compatibility", "reliability", "security")

CHECKS = {
    "usability": {"name": "Usability: every error and success message says what happened and what the person should do next", "risk": "medium"},
    "accessibility": {"name": "Accessibility: the whole flow works with the keyboard only (visible focus, labelled fields) and nothing is cut off at 200% browser zoom", "risk": "medium"},
    "compatibility": {"name": "Compatibility: the flow works in Chrome and Edge and at phone screen width (browser device mode)", "risk": "low"},
    "reliability": {"name": "Reliability: double click, page refresh, Back, or losing the connection (developer tools, offline) never duplicates or loses data", "risk": "high"},
    "security": {"name": "Security: a signed-out or unauthorised user cannot do this, and sensitive data never shows in the URL, responses or error messages", "risk": "high"},
}

# the story is about something a person sees
_SCREEN = re.compile(r"\b(screen|page|form|button|dialog|field|display\w*|show\w*|view\w*|enter\w*|select\w*|click\w*|checkout|dashboard|message|ui|website|app)\b", re.I)
# it changes data, so doing it twice or half-way matters
_CHANGE = re.compile(r"\b(submit\w*|pay\w*|refund\w*|order\w*|creat\w*|sav\w*|updat\w*|delet\w*|transfer\w*|send\w*|book\w*|upload\w*|register\w*|cancel\w*)\b", re.I)
# it touches who-may-do-what or sensitive data
_SENSITIVE = re.compile(r"\b(log ?in|sign ?in|password|role\w*|permission\w*|auth\w*|card\w*|cvv|payment\w*|refund\w*|account\w*|personal|email|token|admin\w*|agent\w*|customer\w*)\b", re.I)


def nfr_standard_checks(story_text: str) -> list[dict]:
    """The checks that fit this story, in the order of NON_FUNCTIONAL. Every story gets at least two."""
    text = story_text or ""
    wanted = set()
    if _SCREEN.search(text):
        wanted |= {"usability", "accessibility", "compatibility"}
    if _CHANGE.search(text):
        wanted.add("reliability")
    if _SENSITIVE.search(text):
        wanted.add("security")
    if len(wanted) < 2:
        wanted |= {"usability", "reliability"}
    return [{**CHECKS[kind], "type": kind} for kind in NON_FUNCTIONAL if kind in wanted]
