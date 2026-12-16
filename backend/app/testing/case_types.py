"""Which kind of automated test can check a case: unit, api, browser, or none (manual).

Deterministic and explainable (no model call): a case that can only be checked in a browser is never sent to API
generation, where it used to come back as a skipped test that proves nothing."""
from __future__ import annotations

import re

MANUAL = re.compile(r"\b(visual(?:ly)?|look and feel|usability|exploratory|manually|captcha|otp|one-time code|email inbox|"
                    r"sms|print(?:ed|out)?|screen reader|colou?r contrast|subjective|feels?|clear guidance|easy to understand|"
                    r"user[- ]friendly|intuitive|helpful)\b")
# only a browser can check these
STRONG_BROWSER = re.compile(r"\b(refresh(?:es|ing)?|reload\w*|back button|browser|double[- ]click\w*|offline|keyboard|tab key|"
                            r"focus\w*|scroll\w*|drag\w*|hover\w*|layout|responsive|navigat\w*|tooltip|field retains|"
                            r"entered (?:data|values?)|preserv\w* (?:the )?(?:entered|form))\b")
# UI words that often describe a result an API test can check too ("the error is shown"): browser only if nothing else fits
WEAK_BROWSER = re.compile(r"\b(page|screen|button|clicks?|displayed|shown|visible|hidden|link|menu|dropdown|toast|banner|"
                          r"modal|dialog|form)\b")
API = re.compile(r"\b(api|endpoint|status code|http|response|headers?|json|payload|request body|"
                 r"(?:get|post|put|patch|delete) /|40[0-9]|42[0-9]|50[0-9]|201|200)\b")
UNIT = re.compile(r"\b(round(?:ing|ed|s)?|calculat\w*|comput\w*|format\w*|pars\w*|convert\w*|sum|total of|half[- ]up|"
                  r"decimal|boundar\w*|validat\w*|rule|limit|minimum|maximum|exceeds?|refused|rejected|accepted)\b")

# which test kinds can check a case of each type (a browser test can also check API-level behaviour through the UI)
COMPATIBLE = {"unit": {"unit", "integration", "api", "browser"}, "api": {"api", "integration", "browser"},
              "browser": {"browser"}, "manual": set()}


def classify(case: dict) -> tuple[str, str]:
    """(type, reason) for one test case."""
    title = str(case.get("title", ""))
    text = " ".join([title, str(case.get("preconditions", "")), " ".join(map(str, case.get("steps") or [])),
                     str(case.get("expected", ""))]).lower()
    if m := MANUAL.search(text):
        return "manual", f"needs a person ('{m.group(0)}')"
    checkable = re.search(r"\bexact(?:ly)?\b|\bmatch(?:es)?\b|['\"\u2018\u201c][^'\"\u2019\u201d]{3,}['\"\u2019\u201d]", text)
    if case.get("technique") in ("usability", "accessibility", "exploratory") and not checkable:
        return "manual", f"{case.get('technique')} check: needs a person"
    if m := STRONG_BROWSER.search(text):
        return "browser", f"needs a real page ('{m.group(0)}')"
    if m := API.search(text):
        return "api", f"checks the service's responses ('{m.group(0)}')"
    if m := UNIT.search(text):
        return "unit", f"a rule that can be checked directly ('{m.group(0)}')"
    if m := WEAK_BROWSER.search(text):
        return "browser", f"describes the page only ('{m.group(0)}')"
    return "api", "checks behaviour through the service"


def fits(case_type: str, kind: str) -> bool:
    return kind in COMPATIBLE.get(case_type, set())


def split(cases: list[dict], kind: str) -> tuple[list[dict], list[dict]]:
    """(cases this kind of test can check, the rest with the reason)."""
    keep, left = [], []
    for c in cases:
        t, why = classify(c)
        if fits(t, kind):
            keep.append(c)
        else:
            needs = "a person" if t == "manual" else f"a {t} test"
            left.append({"case_id": c.get("id"), "title": c.get("title", ""), "type": t,
                         "reason": f"{why}; a {kind} test cannot check it, it needs {needs}"})
    return keep, left
