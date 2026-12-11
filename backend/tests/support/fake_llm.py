"""TEST-ONLY fake language model. It is NOT part of the application and cannot be switched on in a running QAForge.

The test suite installs it in place of the real providers (`install()`), so workflows, gates and the API can be tested
offline and deterministically. Outputs are rule-based but schema-valid and are built from the structured `inputs` that each
agent passes to the gateway. It proves plumbing, not model quality: quality is measured by `evals/run_evals.py` on real models.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Optional, Type

import numpy as np
from pydantic import BaseModel

MOCK_TRANSCRIPT = ("Refund page bug: I refunded 99.995 rupees on order ORD-1004 and the balance went down by "
                   "100 rupees instead of 99.99 or 100.00 consistently. Happens every time on the refund screen.")


# ------------------------------------------------------------------------------ embeddings
def hash_embed(texts: list[str], dim: int = 384) -> np.ndarray:
    out = np.zeros((len(texts), dim), dtype=np.float32)
    for i, t in enumerate(texts):
        toks = re.findall(r"[a-z0-9]+", (t or "").lower())
        grams = toks + [f"{a}_{b}" for a, b in zip(toks, toks[1:])]
        for g in grams:
            h = int(hashlib.md5(g.encode()).hexdigest(), 16)
            out[i, h % dim] += 1.0 if (h >> 8) % 2 else -1.0
        n = np.linalg.norm(out[i])
        if n:
            out[i] /= n
    return out


# ------------------------------------------------------------------------------ dispatcher
def respond(agent: str, schema: Optional[Type[BaseModel]], messages: list[dict], hint: dict) -> str:
    name = schema.__name__ if schema else "text"
    fn = _GENERATORS.get(name)
    if fn is None:
        return "OK (fake response)" if schema is None else json.dumps({})
    return json.dumps(fn(hint or {}), ensure_ascii=False)


# ------------------------------------------------------------------------------ helpers
def _num_in(text: str, words: tuple[str, ...]) -> Optional[int]:
    m = re.search(r"(?:at most|maximum of|max(?:imum)?|up to|no more than)\s+(\d+)\s+(?:partial\s+)?refunds?", text, re.I)
    return int(m.group(1)) if m else None


def _story_key(h: dict) -> str:
    return (h.get("story") or {}).get("key", "STORY").replace("-", "")


# ------------------------------------------------------------------ Requirements Analyst
def _analysis(h: dict) -> dict:
    story = h.get("story", {})
    acs = story.get("acceptance_criteria", [])
    vague = ("appropriate", "quickly", "correct", "properly", "user-friendly", "fast", "etc", "as expected")
    assessments, questions = [], []
    for ac in acs:
        txt = ac["text"]
        is_vague = any(v in txt.lower() for v in vague)
        assessments.append({"ac_id": ac["id"], "text": txt, "testable": not is_vague,
                            "score": 0.45 if is_vague else 0.9,
                            "issue": "Vague wording: expected result is not measurable" if is_vague else ""})
    full = (story.get("description", "") + " " + " ".join(a["text"] for a in acs)).lower()
    qn = 1
    if "refund" in full and "minimum" not in full:
        questions.append({"id": f"Q{qn}", "question": "What is the minimum refund amount (e.g. ₹1 or ₹0.01)?",
                          "why": "Needed for boundary tests on the refund amount", "related_ac": acs[0]["id"] if acs else None}); qn += 1
    if ("rupee" in full or "₹" in full or "amount" in full) and "round" not in full:
        questions.append({"id": f"Q{qn}", "question": "How are amounts with more than 2 decimals rounded (half-up, banker's, truncate)?",
                          "why": "Past bug BUG-305 was a rounding defect in refunds", "related_ac": None}); qn += 1
    for a in assessments:
        if not a["testable"]:
            questions.append({"id": f"Q{qn}", "question": f"Can you make {a['ac_id']} measurable? ('{a['text'][:60]}...')",
                              "why": "Untestable acceptance criterion", "related_ac": a["ac_id"]}); qn += 1
    if "cvv" in full or "saved card" in full:
        # what a thorough-but-chatty model asks about a thin card story; most are non-blocking with a conventional default
        card_qs = [
            ("What qualifies a user as a 'returning customer' for this feature?", True, "A returning customer has at least one earlier successful order and one saved card."),
            ("Where in checkout should saved cards be displayed, and are they shown automatically or only after user action?", False, "Shown automatically at the payment step."),
            ("Is CVV re-entry mandatory every time a saved card is used, and for all card brands?", True, "Mandatory every time, all brands."),
            ("What CVV validation rules apply for saved cards: allowed length, numeric-only, brand-specific rules, masking, and error messages?", False, "3 digits (4 for Amex), numeric, masked."),
            ("What should happen if CVV is missing, invalid, or the payment authorization fails after CVV entry?", True, "Inline error for CVV; user stays on checkout after a declined authorization."),
            ("Should the system return only brand and last4 in both the UI and API responses for saved cards?", False, "Yes, brand and last4 only."),
            ("What is the expected display format for saved cards, for example 'Visa ending 1234' or separate brand and last4 fields?", False, "'Visa ending 1234'."),
            ("How should unknown or unsupported card brands be displayed?", False, "Generic card icon with last 4."),
            ("Can a customer have multiple saved cards, and if so, how are they ordered and is one selected by default?", False, "Multiple cards, most recently used first, preselected."),
            ("What happens when a returning customer has no saved cards or saved cards are unavailable?", False, "Show the normal card form."),
            ("If payment with a saved card fails and the user retries, must applied checkout state such as coupons be preserved?", False, "Checkout state is preserved on retry."),
            ("Are there any role, region, device, or guest/registered-user restrictions for use of saved cards at checkout?", False, "Registered customers only."),
        ]
        questions = [{"id": f"Q-{i}", "question": q, "why": "Needed to define expected results", "related_ac": acs[0]["id"] if acs else None,
                      "blocking": b, "assumed_answer": a} for i, (q, b, a) in enumerate(card_qs, 1)]
    mismatches = []
    story_max = _num_in(full, ())
    code_max = (h.get("code_facts") or {}).get("MAX_PARTIAL_REFUNDS")
    if story_max and code_max and int(code_max) != story_max:
        mismatches.append({"description": "Maximum number of partial refunds differs between story and code",
                           "story_says": f"at most {story_max} partial refunds",
                           "code_says": f"MAX_PARTIAL_REFUNDS = {code_max}",
                           "code_ref": (h.get("code_facts") or {}).get("MAX_PARTIAL_REFUNDS_ref", "refunds.py"),
                           "severity": "high"})
    suggested = []
    for b in h.get("related_bugs", [])[:3]:
        if "chargeback" in (b.get("title", "") + b.get("body", "")).lower():
            suggested.append("Refunds must be blocked for orders with an open or completed chargeback (see BUG-231).")
    amb = round(min(1.0, 0.15 + 0.15 * len(questions) + 0.2 * len(mismatches)), 2)
    return {"ambiguity_score": amb,
            "summary": f"{len(acs)} acceptance criteria reviewed; {len(questions)} open questions; "
                       f"{len(mismatches)} story/code mismatch(es).",
            "acceptance_criteria": assessments, "questions": questions, "mismatches": mismatches,
            "suggested_acceptance_criteria": suggested, "injection_warnings": h.get("injection_flags", [])}


# ------------------------------------------------------------------ conditions
def _conditions(h: dict) -> dict:
    story = h.get("story", {})
    acs = story.get("acceptance_criteria", [])
    conds, n = [], 1

    def add(name, typ, source, risk, why=""):
        nonlocal n
        conds.append({"id": f"C{n}", "name": name, "type": typ, "source": source, "risk": risk, "rationale": why})
        n += 1

    for ac in acs:
        t = ac["text"].lower()
        if "amount" in t or "refund" in t and "partial" in t:
            add("Refund amount entered by the agent", "input", ac["id"], "high", "Core input with boundaries")
        if "balance" in t or "remaining" in t or "exceed" in t:
            add("Remaining refundable balance", "rule", ac["id"], "high", "Upper bound of a refund")
        if "status" in t or "state" in t:
            add("Order status transitions (paid → partially refunded → fully refunded)", "state", ac["id"], "high")
        if "partial refunds" in t or "number of" in t or "at most" in t:
            add("Number of partial refunds per order", "rule", ac["id"], "medium")
        if "notif" in t or "email" in t:
            add("Customer notification after refund", "integration", ac["id"], "low")
        if "audit" in t or "history" in t:
            add("Refund history / audit trail", "rule", ac["id"], "medium")
    for ans in h.get("answers", []):
        if "round" in ans.get("question", "").lower():
            add("Currency rounding of fractional amounts", "rule", f"PO answer {ans.get('id', '')}", "high",
                ans.get("answer", ""))
    for b in h.get("related_bugs", []):
        title = b.get("title", "")
        if "chargeback" in title.lower():
            add("Refund attempt on an order with a chargeback", "risk", b.get("key", ""), "high", "Regression of a past defect")
        elif "round" in title.lower() and not any("rounding" in c["name"].lower() for c in conds):
            add("Currency rounding of fractional amounts", "rule", b.get("key", ""), "high", "Past defect area")
    for m in h.get("mismatches", []):
        add("Partial-refund limit (story vs code mismatch)", "rule", m.get("code_ref", "code"), "high", m.get("description", ""))
    for chk in h.get("standard_checks", []):
        add(chk["name"], chk.get("type", "rule"), "project_context", chk.get("risk", "medium"), "Standard check for this module")
    add("Authorisation: only support agents with refund permission", "security", "API spec", "medium")
    add("Duplicate submission (idempotency)", "security", "API spec", "medium")
    # de-duplicate by name
    seen, uniq = set(), []
    for c in conds:
        if c["name"] in seen:
            continue
        seen.add(c["name"])
        c["id"] = f"C{len(uniq) + 1}"
        uniq.append(c)
    return {"conditions": uniq}


# ------------------------------------------------------------------ test cases
def _cases(h: dict) -> dict:
    key = _story_key(h)
    story = h.get("story", {})
    skey = story.get("key", "STORY")
    conds = h.get("conditions", [])
    feedback = (h.get("feedback") or "").lower()
    revision = bool(h.get("revision"))
    mem = " ".join(h.get("team_memory", [])).lower()
    gherkin = "gherkin" in mem
    order_amt, refunded = 1000, 400
    remaining = order_amt - refunded
    cases: list[dict] = []

    def add(title, covers, technique, priority, pre, steps, expected, sources, conf=0.85, data=None, assumptions=None):
        n = len(cases) + 1
        if gherkin:
            steps = [f"Given {pre[0] if pre else 'a paid order'}"] + [f"When {s[0].lower() + s[1:]}" for s in steps[:-1]] + \
                    ([f"And {steps[-1][0].lower() + steps[-1][1:]}"] if steps else [])
        cases.append({"id": f"TC-{key}-{n:02d}", "title": title, "covers": covers, "technique": technique,
                      "priority": priority, "preconditions": pre, "steps": steps, "expected": expected,
                      "data_ref": data, "sources": sources, "confidence": conf, "assumptions": assumptions or []})

    ac_ids = [a["id"] for a in story.get("acceptance_criteria", [])]
    ac1 = ac_ids[0] if ac_ids else skey
    ac2 = ac_ids[1] if len(ac_ids) > 1 else ac1
    ac3 = ac_ids[2] if len(ac_ids) > 2 else ac1
    cid = lambda word: next((c["id"] for c in conds if word in c["name"].lower()), None)  # noqa: E731
    c_amount, c_bal, c_state = cid("amount"), cid("balance"), cid("status")
    c_count, c_round, c_cb = cid("number of partial"), cid("rounding"), cid("chargeback")
    c_auth, c_idem, c_notif, c_limit = cid("authoris"), cid("duplicate submission"), cid("notification"), cid("limit")
    pre = [f"Order ORD-1001 paid ₹{order_amt:,} by card", f"₹{refunded} already refunded"]

    add("Partial refund of a valid amount succeeds", [ac1, c_amount], "happy_path", "P1", pre,
        ["Open order ORD-1001 in the refunds screen", "Enter refund amount ₹250.00", "Click 'Submit refund'"],
        "Success message 'Refund of ₹250.00 initiated'; refundable balance shows ₹350.00; order status 'Partially refunded'",
        [f"{skey} {ac1}"], 0.92, "DS-%s-01" % key)
    add("Refund of zero amount is rejected", [ac1, c_amount], "equivalence", "P2", pre,
        ["Open order ORD-1001", "Enter refund amount ₹0", "Click 'Submit refund'"],
        "Validation error 'Enter an amount greater than zero'; no refund created", [f"{skey} {ac1}"], 0.86, "DS-%s-01" % key)
    add("Refund of a negative amount is rejected", [ac1, c_amount], "equivalence", "P2", pre,
        ["Open order ORD-1001", "Enter refund amount ₹-50", "Click 'Submit refund'"],
        "Validation error shown; no refund created", [f"{skey} {ac1}"], 0.84)
    add("Refund of exactly the remaining balance fully refunds the order", [ac2, c_bal, c_state], "boundary", "P1", pre,
        ["Open order ORD-1001", f"Enter refund amount ₹{remaining}.00", "Click 'Submit refund'"],
        "Refund accepted; balance ₹0.00; order status changes to 'Fully refunded'", [f"{skey} {ac2}"], 0.9, "DS-%s-02" % key)
    add("Refund of remaining balance + ₹0.01 is rejected", [ac2, c_bal], "boundary", "P1", pre,
        ["Open order ORD-1001", f"Enter refund amount ₹{remaining}.01", "Click 'Submit refund'"],
        "Error 'Exceeds refundable amount'; balance unchanged at ₹600.00", [f"{skey} {ac2}"], 0.9, "DS-%s-02" % key)
    add("Refund of remaining balance − ₹0.01 leaves ₹0.01 refundable", [ac2, c_bal], "boundary", "P2", pre,
        ["Open order ORD-1001", f"Enter refund amount ₹{remaining - 1}.99", "Click 'Submit refund'"],
        "Refund accepted; balance ₹0.01; status 'Partially refunded'", [f"{skey} {ac2}"], 0.82, "DS-%s-02" % key)
    if c_state:
        add("Second partial refund updates balance and keeps 'Partially refunded'", [ac3, c_state], "state_transition", "P2", pre,
            ["Refund ₹100", "Refund another ₹100", "Reload the order"],
            "Two refund entries in history; balance ₹400.00; status 'Partially refunded'", [f"{skey} {ac3}"], 0.85)
        add("Refund on a cancelled order is blocked", [ac3, c_state], "decision_table", "P2",
            ["Order ORD-1003 cancelled before capture"], ["Open order ORD-1003", "Try to submit a refund of ₹10"],
            "Refund button disabled; message 'Order is not refundable in status Cancelled'", [f"{skey} {ac3}"], 0.8, "DS-%s-03" % key)
    if c_count or c_limit:
        limit = h.get("story_limit") or 3
        add(f"Refund number {limit + 1} on the same order is blocked", [x for x in [c_count, c_limit] if x], "boundary", "P1", pre,
            [f"Submit {limit} partial refunds of ₹10 each", f"Submit refund number {limit + 1} of ₹10"],
            f"Error 'Maximum of {limit} partial refunds reached'; no new refund created",
            [f"{skey} AC", *(m.get("code_ref", "") for m in h.get("mismatches", []))], 0.75, "DS-%s-04" % key,
            assumptions=["Story limit (3) is correct; code currently allows 5 — see mismatch"] if h.get("mismatches") else [])
    if c_round:
        add("Fractional amount ₹99.995 is rounded consistently", [c_round], "past_bug", "P1", pre,
            ["Open order ORD-1001", "Enter refund amount ₹99.995", "Submit"],
            "Amount rounded half-up to ₹100.00 in confirmation, balance and refund history", ["BUG-305", "PO answer"], 0.8, "DS-%s-05" % key)
    if c_auth:
        add("User without refund permission cannot refund (API)", [c_auth], "security", "P2",
            ["User viewer@shop.test has role 'viewer'"],
            ["POST /api/orders/ORD-1001/refunds with amount 10 as the viewer user"],
            "HTTP 403; no refund created", ["API spec POST /api/orders/{id}/refunds"], 0.8)
    if c_idem:
        add("Duplicate refund request with the same idempotency key is ignored", [c_idem], "negative", "P2", pre,
            ["POST a refund of ₹50 with Idempotency-Key K1", "Repeat the same request with Idempotency-Key K1"],
            "Second call returns the first refund; only one refund recorded", ["API spec POST /api/orders/{id}/refunds"], 0.78)
    # first pass deliberately misses the notification AC so the Critic's reflection loop is visible in demos
    if c_notif and (revision or "notif" in feedback or c_notif.lower() in feedback.lower()):
        add("Customer gets a refund notification", [c_notif], "happy_path", "P3", pre,
            ["Submit a refund of ₹20", "Check the notification outbox"],
            "One email to the customer with amount ₹20.00 and order id", [f"{skey}"], 0.7)
    if c_cb:
        add("Refund after a chargeback is blocked", [c_cb], "past_bug", "P1",
            ["Order ORD-1002 has an open chargeback"], ["Open order ORD-1002", "Enter refund amount ₹50", "Submit"],
            "Error 'Refund not allowed: order has a chargeback'; no refund created", ["BUG-231"], 0.88, "DS-%s-06" % key)
    for c in conds:
        if c.get("source") == "project_context":
            nfr = c.get("type") in ("usability", "accessibility", "compatibility", "reliability", "security")
            add(f"Standard check: {c['name'][:90]}", [c["id"]], c["type"] if nfr else "negative", "P1" if c.get("risk") == "high" else "P2",
                ["Registered customer with a saved card"], ["Perform the scenario described by the check", "Inspect UI, API response and logs"],
                "Behaviour matches the project standard; no card data beyond brand and last 4 is exposed", ["project_context"], 0.75)
    for extra in h.get("more_requests", []):
        add(f"Additional: {extra[:80]}", [ac1], "exploratory", "P3", pre, ["Follow tester request", extra[:120]],
            "Behaviour matches the clarified requirement", [f"{skey}", "tester request"], 0.6)
    src = {c["id"]: c.get("source", "") for c in conds}
    for c in cases:
        c["covers"] = [x for x in c["covers"] if x]
        for cid_ in list(c["covers"]):
            s_ = src.get(cid_, "")
            if s_.startswith("AC-") and s_ not in c["covers"]:
                c["covers"].append(s_)
        if "notification" in c["title"].lower():
            c["covers"] += [a for a in ac_ids if "notif" in next((x["text"] for x in story.get("acceptance_criteria", []) if x["id"] == a), "").lower()]
    shown = [m for m in (x.get("meta") or {} for x in h.get("code", [])) if m.get("path") and m.get("line")]
    if shown and cases:          # cite one real snippet, plus one that was never shown (the app must drop it)
        m = shown[0]
        cases[0]["code_refs"] = [f"{m['path']}:{m['line']}", "app/does_not_exist.py:1-9"]
    return {"cases": cases}


def _data(h: dict) -> dict:
    key = _story_key(h)
    ds = [
        {"ref": f"DS-{key}-01", "description": "Paid card order with ₹400 already refunded", "for_cases": [],
         "records": [{"order_id": "ORD-1001", "amount": 1000.00, "paid_by": "card", "refunded": 400.00, "status": "Partially refunded"}]},
        {"ref": f"DS-{key}-02", "description": "Boundary amounts for remaining balance ₹600", "for_cases": [],
         "records": [{"amount": v} for v in (599.99, 600.00, 600.01)]},
        {"ref": f"DS-{key}-03", "description": "Orders in non-refundable states", "for_cases": [],
         "records": [{"order_id": "ORD-1003", "status": "Cancelled"}, {"order_id": "ORD-1005", "status": "Pending capture"}]},
        {"ref": f"DS-{key}-04", "description": "Order with 3 partial refunds already", "for_cases": [],
         "records": [{"order_id": "ORD-1006", "amount": 500.0, "refunds": [10.0, 10.0, 10.0]}]},
        {"ref": f"DS-{key}-05", "description": "Fractional amounts for rounding", "for_cases": [],
         "records": [{"input": "99.995", "expected": "100.00"}, {"input": "10.004", "expected": "10.00"}]},
        {"ref": f"DS-{key}-06", "description": "Order with open chargeback", "for_cases": [],
         "records": [{"order_id": "ORD-1002", "amount": 800.0, "chargeback": "open"}]},
    ]
    for c in h.get("cases", []):
        for d in ds:
            if c.get("data_ref") == d["ref"]:
                d["for_cases"].append(c["id"])
    return {"datasets": ds, "notes": "Synthetic data only; no production records used."}


def _critique(h: dict) -> dict:
    gaps = h.get("coverage_gaps", [])
    dups = h.get("duplicates", [])
    ungrounded = h.get("ungrounded", [])
    issues = []
    for c in h.get("cases", []):
        if len(c.get("expected", "")) < 15:
            issues.append(f"{c['id']}: expected result too vague")
    revise = bool(gaps or dups) and not h.get("final_pass")
    fb = []
    if gaps:
        fb.append("Add cases for: " + ", ".join(gaps) + ". High-risk conditions need at least 2 cases or 1 P1 case.")
    if dups:
        fb.append("Remove or merge duplicates: " + "; ".join(dups))
    if ungrounded:
        fb.append("Cite a source for: " + ", ".join(ungrounded))
    return {"verdict": "revise" if revise else "pass", "coverage_gaps": gaps, "duplicates": dups,
            "ungrounded": ungrounded, "quality_issues": issues, "feedback": " ".join(fb) or "Looks complete.",
            "score": round(max(0.3, 1 - 0.1 * len(gaps) - 0.05 * len(dups) - 0.05 * len(issues)), 2)}


def _scripts(h: dict) -> dict:
    cases = h.get("cases", [])
    key = _story_key(h).lower()
    lines = ['"""Generated by QAForge Automation Engineer agent. Review before merging."""',
             "import re", "", "import pytest", "from playwright.sync_api import Page, expect", "",
             "from tests.pages.refund_page import RefundPage", "", ""]
    covered = []
    for c in cases[:8]:
        fn = re.sub(r"[^a-z0-9]+", "_", c["title"].lower()).strip("_")[:60]
        amt = re.search(r"₹\s?(-?[\d,]+(?:\.\d+)?)", " ".join(c.get("steps", [])))
        amount = amt.group(1).replace(",", "") if amt else "10"
        order = re.search(r"ORD-\d+", " ".join(c.get("steps", []) + c.get("preconditions", [])))
        order_id = order.group(0) if order else "ORD-1001"
        expect_txt = c.get("expected", "").split(";")[0].replace('"', "'")[:70]
        lines += [f"@pytest.mark.case(\"{c['id']}\")",
                  f"def test_{fn}(page: Page, base_url: str):",
                  f"    \"\"\"{c['title']}\"\"\"",
                  "    refund = RefundPage(page, base_url)",
                  f"    refund.open(\"{order_id}\")",
                  f"    refund.submit_refund(\"{amount}\")",
                  f"    expect(refund.message).to_contain_text(re.compile(r\"{re.escape(expect_txt.split(';')[0][:30])}\", re.I))",
                  "", ""]
        covered.append(c["id"])
    return {"files": [{"path": f"tests/generated/test_{key}_refunds.py", "content": "\n".join(lines).rstrip() + "\n"}],
            "covers_cases": covered, "notes": "Uses the existing RefundPage page object."}


def _triage(h: dict) -> dict:
    err = (h.get("error", "") + " " + h.get("log_tail", "")).lower()
    hist = h.get("history", [])
    flips = sum(1 for a, b in zip(hist, hist[1:]) if a != b)
    if flips >= 2:
        return {"category": "flaky", "confidence": 0.82,
                "explanation": f"The test alternates between pass and fail across recent runs ({' → '.join(hist[-6:])}) "
                               "without related code changes; the assertion depends on timing of the history list.",
                "evidence": [f"history {hist}", "no change to history code in last commit"],
                "suggested_action": "Quarantine and add to the weekly flaky report."}
    if "waiting for locator" in err or "element not found" in err or ("timeout" in err and "locator" in err):
        return {"category": "script_locator", "confidence": 0.86,
                "explanation": "The test timed out waiting for a locator that no longer exists. The DOM diff shows the "
                               "submit button's id changed in the last commit while the page itself rendered correctly.",
                "evidence": ["error message", "DOM snapshot diff", "commit diff of refund.html"],
                "suggested_action": "Run the Self-Healing agent to propose a stable data-testid locator."}
    if "assert" in err and ("expected" in err or "==" in err or "≠" in err or "!=" in err):
        return {"category": "product_bug", "confidence": 0.91,
                "explanation": "The page loaded and the action completed, but the computed refund balance is wrong. "
                               "The failure is deterministic across retries and matches a recent change to amount rounding.",
                "evidence": ["assertion values", "3/3 retries failed", "diff in refunds.py rounding"],
                "suggested_action": "File a product bug with the evidence; link to the refund story."}
    if "econnrefused" in err or "503" in err or "502" in err or "dns" in err:
        return {"category": "environment", "confidence": 0.8,
                "explanation": "The test could not reach the service; infrastructure error, not product behaviour.",
                "evidence": ["connection error in log"], "suggested_action": "Notify DevOps and re-run when healthy."}
    return {"category": "product_bug", "confidence": 0.55, "explanation": "Unclear failure; low confidence.",
            "evidence": ["error message"], "suggested_action": "Route to a human with the evidence attached."}


def _bug(h: dict) -> dict:
    dup = h.get("duplicate_candidate")
    return {"title": h.get("title_hint") or "Refund balance is wrong for fractional amounts",
            "severity": "P2",
            "summary": "Partial refund of a fractional amount reduces the refundable balance by a different amount "
                       "than the one shown in the confirmation.",
            "steps_to_reproduce": ["Open order ORD-1001 (paid ₹1,000; ₹400 refunded)", "Enter refund amount 99.995",
                                   "Submit the refund", "Read the remaining balance"],
            "expected": "Balance ₹500.00 (99.995 rounded half-up to ₹100.00)",
            "actual": h.get("actual") or "Balance ₹500.01 (amount truncated to ₹99.99)",
            "environment": "staging · sample-app · Chromium", "evidence": h.get("evidence_refs", []),
            "suspected_area": "app/refunds.py · round_amount()",
            "duplicate_of": dup.get("key") if dup and dup.get("score", 0) >= 0.6 and dup.get("status") != "Closed" else None,
            "duplicate_reason": (f"Possible REGRESSION of {dup['key']} ('{dup['title']}', closed) — same area and symptom; "
                                 "filed as a new bug and linked." if dup and dup.get("status") == "Closed" and dup.get("score", 0) >= 0.3
                                 else (f"Similar to {dup['key']} (similarity {dup['score']})" if dup else "")),
            "related_requirement": h.get("requirement")}


def _heal(h: dict) -> dict:
    new = h.get("candidate") or {}
    return {"file": h.get("file", "tests/pages/refund_page.py"), "old_locator": h.get("old_locator", "#refund-btn"),
            "new_locator": new.get("locator", "[data-testid='submit-refund']"), "strategy": "test_id",
            "confidence": 0.9, "rationale": "Old id was removed; the only button with matching text 'Submit refund' "
                                            "and role=button now carries data-testid='submit-refund', which is stable."}


def _impact(h: dict) -> dict:
    tests = [{"test": t["test"], "reason": t["reason"], "risk": t.get("risk", "medium")} for t in h.get("candidates", [])]
    return {"changed_modules": h.get("modules", []), "selected_tests": tests,
            "summary": f"{len(h.get('changed_files', []))} files changed in {', '.join(h.get('modules', [])) or 'no module'}; "
                       f"{len(tests)} tests selected."}


def _insights(h: dict) -> dict:
    m = h.get("metrics", {})
    return {"headline": f"{m.get('failing_tests', 0)} failing test(s)",
            "highlights": [f"{m.get('approved_cases', 0)} AI test cases approved ({m.get('acceptance_rate', 0)}% acceptance)",
                           f"Traceability: {m.get('traceability', 0)}% of stories have executed tests"],
            "risks": [f"{m.get('open_p1', 0)} open P1 defects", f"{m.get('failing_tests', 0)} failing tests in last run"],
            "recommendation": "Fix open P1 defects before release." if m.get("open_p1") else "Ready for release sign-off."}


def _qa(h: dict) -> dict:
    chunks = h.get("chunks", [])
    if not chunks:
        return {"answer": "I couldn't find anything about that in the team's knowledge base.", "citations": [], "confidence": 0.2}
    parts = [f"- {c['title']}: {c['body'][:160].strip()}…" for c in chunks[:4]]
    return {"answer": "Here's what the team's history says:\n" + "\n".join(parts),
            "citations": [c["source_id"] for c in chunks[:4]], "confidence": 0.7}


def _resolution(h: dict) -> dict:
    # offline mode never claims a document answers a question
    return {"resolutions": []}


def _context_draft(h: dict) -> dict:
    return {"glossary": {}, "facts": []}


def _plan(h: dict) -> dict:
    return {"goal": h.get("goal", "Prepare QA"), "steps": [
        {"step": "Analyse requirement", "agent": "requirements_analyst"},
        {"step": "Clarify with PO", "agent": "human_gate"},
        {"step": "Build condition list", "agent": "test_designer"},
        {"step": "Design cases", "agent": "test_designer", "parallel_group": "design"},
        {"step": "Create data", "agent": "test_data", "parallel_group": "design"},
        {"step": "Review", "agent": "critic"},
        {"step": "Tester review", "agent": "human_gate"},
        {"step": "Publish", "agent": "orchestrator"}]}


def _judge(h: dict) -> dict:
    cov = h.get("coverage_ratio", 0.8)
    return {"coverage": round(5 * cov, 1), "correctness": 4.0, "clarity": 4.2, "grounding": round(5 * h.get("grounded_ratio", 0.9), 1),
            "comments": "Mock judge: scores derived from deterministic coverage and grounding checks."}


def _grounding(h: dict) -> dict:
    """Test-only: a case is 'invented' when it mentions a planted word; everything else counts as supported."""
    planted = ("sms", "cashback", "loyalty", "wallet")
    out = []
    for c in h.get("cases", []):
        txt = json.dumps(c).lower()
        bad = [w for w in planted if w in txt]
        out.append({"case_id": c["id"], "verdict": "unsupported" if bad else "supported", "invented": bad, "reason": "test double"})
    return {"verdicts": out}


def _lessons(h: dict) -> dict:
    lessons = []
    for fb in h.get("feedback", []):
        if fb.get("decision") == "edited" and fb.get("edit_diff"):
            d = fb["edit_diff"]
            if "expected" in d:
                lessons.append("Expected results must name the exact UI message AND the resulting balance/state.")
            if "steps" in d:
                lessons.append("Write steps as Gherkin (Given/When/Then).")
        if fb.get("decision") == "rejected" and fb.get("reason"):
            lessons.append(f"Avoid cases like: {fb['reason'][:120]}")
    return {"lessons": sorted(set(lessons))}


def _onboard(h: dict) -> dict:
    f = h.get("facts", {})
    langs = ", ".join(f.get("languages", {}) if isinstance(f.get("languages"), dict) else f.get("languages", [])) or "unknown language"
    fw = ", ".join(f.get("frameworks", [])) or "no detected framework"
    mods = f.get("modules", [])
    high = ("pay", "refund", "checkout", "auth", "order", "billing", "security", "account")
    out = {"description": f"{h.get('name', 'The application')} is a {langs} application ({fw}) with {len(mods)} modules.",
           "modules": [{"name": m["name"], "description": f"Handles {m['name'].replace('_', ' ')} ({m['files']} source files).",
                        "risk": "high" if any(k in m["name"].lower() for k in high) else "low"} for m in mods],
           "conventions": [f"Tests use {', '.join(f.get('test_frameworks', []))} and live in {', '.join(f.get('test_dirs', [])) or 'no detected folder'}."
                           if f.get("test_frameworks") else "No test framework detected."],
           "risks": ([] if f.get("ci_files") else ["No CI pipeline file found."]) + ([] if f.get("test_dirs") else ["No test folder found."]),
           "open_questions": ["Which test accounts and test data should be used?", "Which environments exist besides local?"]}
    return out


_GENERATORS: dict[str, Any] = {
    "AppProfileDraft": _onboard,
    "AnalysisReport": _analysis, "ConditionSet": _conditions, "TestCaseSet": _cases, "TestDataBundle": _data,
    "CritiqueReport": _critique, "ScriptBundle": _scripts, "TriageResult": _triage, "BugReport": _bug,
    "HealProposal": _heal, "ImpactResult": _impact, "InsightsReport": _insights, "QAAnswer": _qa,
    "RunPlan": _plan, "JudgeScore": _judge, "GroundingVerdicts": _grounding, "MemoryLessons": _lessons,
    "ResolutionBatch": _resolution, "ContextDraft": _context_draft,
}


# ------------------------------------------------------------------------------ provider + installer
def _est(x) -> int:
    return max(1, len(x if isinstance(x, str) else json.dumps(x, default=str)) // 4)


class FakeProvider:
    """Same surface as app.llm.providers.OpenAICompatProvider, but answers from the generators above."""
    name = "fake"
    configured = True

    def chat(self, model, messages, *, json_mode=False, temperature=None, max_tokens=0, reasoning_style=False, meta=None):
        from app.llm.providers import ChatResponse
        meta = meta or {}
        text = respond(agent=meta.get("agent", ""), schema=meta.get("schema"), messages=messages, hint=meta.get("inputs") or {})
        return ChatResponse(text=text, tokens_in=_est(messages), tokens_out=_est(text))

    def embed(self, model, texts):
        return hash_embed(texts).tolist(), sum(len(t) // 4 + 1 for t in texts)

    def transcribe(self, model, filename, data):
        return MOCK_TRANSCRIPT

    def list_models(self):
        return []


def install() -> None:
    """Route every provider lookup in the gateway to the fake. Safe to call more than once."""
    import app.llm.gateway as gw
    fake = FakeProvider()
    gw.get_provider = lambda name: fake
