#!/usr/bin/env python3
"""Builds the CartCraft git repository for the QAForge real-system test: a synthetic but realistic history (so the gate's
co-change and hotspot checks have something to find) and one branch per scenario.

Commands (run from the kit folder, Python 3.12+, git installed, GitHub CLI `gh` installed and logged in for push/rerun):

  python tools/make_scenarios.py init  --app cartcraft --dest C:\\work\\cartcraft --remote https://github.com/YOU/cartcraft.git
  python tools/make_scenarios.py list  --dest C:\\work\\cartcraft
  python tools/make_scenarios.py push  --dest C:\\work\\cartcraft gate/safe-copy-change      # pushes the branch and opens its PR
  python tools/make_scenarios.py bump  --dest C:\\work\\cartcraft gate/missing-cochange      # one more commit on the branch
  python tools/make_scenarios.py rerun --dest C:\\work\\cartcraft triage/flaky --times 4      # N sequential CI runs

The history is synthetic: dates are set relative to TODAY so the 90-day hotspot window always sees them. Authors are made up.
Nothing is pushed by `init` except when you add --push-main.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

AUTHORS = [("Asha Verma", "asha@example.invalid"), ("Ravi Nair", "ravi@example.invalid"), ("Meera Iyer", "meera@example.invalid")]
TESTER = ("Dev Tester", "dev.tester@example.invalid")
IGNORE = shutil.ignore_patterns("__pycache__", ".pytest_cache", "reports", "test-results", "*.pyc", "app.log", ".git")


# ------------------------------------------------------------------------------------------------ helpers
def git(repo: Path, *args: str, env: dict | None = None, check: bool = True) -> str:
    r = subprocess.run(["git", "-c", "core.autocrlf=false", *args], cwd=repo, capture_output=True, text=True, encoding="utf-8",
                       env={**os.environ, **(env or {})})
    if check and r.returncode != 0:
        sys.exit(f"git {' '.join(args)} failed:\n{r.stderr.strip()}")
    return r.stdout.strip()


def commit(repo: Path, message: str, days_ago: float, who: tuple[str, str], files: list[str] | None = None) -> None:
    when = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days_ago)).replace(microsecond=0).isoformat()
    env = {"GIT_AUTHOR_NAME": who[0], "GIT_AUTHOR_EMAIL": who[1], "GIT_COMMITTER_NAME": who[0], "GIT_COMMITTER_EMAIL": who[1],
           "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when}
    git(repo, "add", "-A" if files is None else "--", *([] if files is None else files))
    git(repo, "commit", "-q", "--allow-empty", "-m", message, env=env)


def read(repo: Path, rel: str) -> str:
    return (repo / rel).read_text(encoding="utf-8")


def write(repo: Path, rel: str, text: str) -> None:
    p = repo / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="\n")


def replace(repo: Path, rel: str, old: str, new: str) -> None:
    text = read(repo, rel)
    if old not in text:
        sys.exit(f"internal error: expected text not found in {rel}: {old[:60]!r}")
    write(repo, rel, text.replace(old, new, 1))


def touch(repo: Path, rel: str, n: int) -> None:
    """A harmless real edit that changes the file: a revision marker on the last line."""
    text = read(repo, rel)
    if rel.endswith(".json"):
        data = json.loads(text)
        data["_rev"] = n
        write(repo, rel, json.dumps(data, indent=2) + "\n")
        return
    lines = text.rstrip("\n").split("\n")
    if lines and lines[-1].startswith("# rev "):
        lines[-1] = f"# rev {n}"
    else:
        lines.append(f"# rev {n}")
    write(repo, rel, "\n".join(lines) + "\n")


# ------------------------------------------------------------------------------------------------ history
SHIP = "app/shipping.py"
RATES = "app/data/shipping_rates.json"
CONF = "app/config.py"
TPL = "app/templates.py"
PRC = "app/pricing.py"
CART = "app/cart.py"
TESTS = "tests/test_cart.py"


def build_history(repo: Path) -> int:
    """(days_ago, message, files touched). Old commits (> 90 days) feed the co-change statistics only; recent ones also feed hotspots."""
    plan: list[tuple[float, str, list[str]]] = []
    # --- old phase: dilutes co-change statistics of templates/config so only the intended pairs stand out
    for i, d in enumerate(range(150, 105, -5)):
        plan.append((d, ["Tweak layout spacing", "Update button label", "Adjust table widths", "Polish page title", "Colour contrast",
                         "Add aria labels", "Spacing again", "Footer text", "Small CSS cleanup"][i % 9], [TPL]))
    for i, d in enumerate(range(140, 100, -5)):
        plan.append((d, f"Config: adjust limit {i + 1}", [CONF]))
    for d in (130, 120, 110):
        plan.append((d, "Pricing: refactor helper", [PRC]))
    for d in (125, 112):
        plan.append((d, "Cart: tidy imports", [CART]))
    # --- recent phase (inside 90 days)
    ship = [(80, [SHIP, RATES, CONF, TPL]), (74, [SHIP, RATES, CONF, TPL]), (66, [SHIP, RATES, CONF, TPL]), (58, [SHIP, RATES, CONF, TPL]),
            (52, [SHIP, RATES, CONF, TPL]), (44, [SHIP, RATES, CONF]), (36, [SHIP, RATES]), (28, [SHIP, RATES]), (21, [SHIP, RATES])]
    for i, (d, files) in enumerate(ship):
        plan.append((d, ["Shipping: add zone table", "Shipping: show delivery days in the UI", "Shipping: free shipping threshold",
                         "Shipping: PIN validation message", "Shipping: courier timeout", "Shipping: tune rates", "Shipping: zone 6 rates",
                         "Shipping: default fee", "Shipping: rounding of fee"][i], files))
    cart_msgs = [(85, "Cart: add quantity limit"), (79, "fix: cart allowed 11 units"), (70, "Cart: remember coupon"),
                 (63, "fix: coupon kept after checkout"), (55, "Cart: view returns lines"), (47, "bug: cart total wrong after coupon change"),
                 (40, "Cart: refactor state"), (33, "Cart: clear on order"), (26, "hotfix: negative quantity accepted"), (12, "Cart: docs")]
    for d, m in cart_msgs:
        plan.append((d, m, [CART] + ([TESTS] if "fix" in m else [])))
    orders_msgs = [(84, "Orders: first version of checkout"), (76, "fix: order number reused after reset"), (68, "Orders: clear cart on success"),
                   (57, "bug: empty cart could be ordered"), (49, "Orders: return total with the order id"), (41, "hotfix: order id padding"),
                   (34, "Orders: refactor counter"), (22, "fix: counter not reset between tests"), (9, "Orders: docstring")]
    for d, m in orders_msgs:
        plan.append((d, m, ["app/orders.py"]))
    for d, m in [(75, "Pricing: apply coupon before tax"), (60, "fix: tax rounding on discounted subtotal"), (45, "Pricing: percent coupon"),
                 (30, "fix: coupon larger than subtotal"), (15, "Pricing: money helper")]:
        plan.append((d, m, [PRC]))
    plan.sort(key=lambda x: -x[0])
    for n, (d, msg, files) in enumerate(plan, 1):
        for f in files:
            touch(repo, f, n)
        commit(repo, msg, d, AUTHORS[n % 3], files)
    return len(plan)


# ------------------------------------------------------------------------------------------------ scenarios
LOYALTY = '''"""Loyalty points: tiers, earning and redeeming. Points are whole numbers; 1 point is worth Rs 0.25 when redeemed."""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_DOWN, Decimal

TIERS = [("Bronze", 0, Decimal("1.00")), ("Silver", 500, Decimal("1.25")), ("Gold", 2000, Decimal("1.50")),
         ("Platinum", 5000, Decimal("2.00"))]
POINT_VALUE = Decimal("0.25")
MAX_REDEEM_SHARE = Decimal("0.50")        # at most half of an order can be paid with points
EXPIRY_DAYS = 365


class LoyaltyError(Exception):
    pass


def tier_for(lifetime_points: int) -> str:
    """Highest tier whose threshold the customer has reached."""
    if lifetime_points < 0:
        raise LoyaltyError("Points cannot be negative")
    name = TIERS[0][0]
    for tier, threshold, _ in TIERS:
        if lifetime_points >= threshold:
            name = tier
    return name


def multiplier_for(tier: str) -> Decimal:
    for name, _, mult in TIERS:
        if name == tier:
            return mult
    raise LoyaltyError(f"Unknown tier {tier}")


def points_for_order(total: Decimal, tier: str) -> int:
    """One point per whole rupee, multiplied by the tier bonus, rounded down."""
    if total < 0:
        raise LoyaltyError("Order total cannot be negative")
    return int((Decimal(int(total)) * multiplier_for(tier)).to_integral_value(rounding=ROUND_DOWN))


def redeemable_rupees(points: int, order_total: Decimal) -> Decimal:
    """Rupees that `points` can take off an order: never more than half of the order."""
    if points < 0:
        raise LoyaltyError("Points cannot be negative")
    value = (Decimal(points) * POINT_VALUE).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    cap = (order_total * MAX_REDEEM_SHARE).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    return min(value, cap)


def points_needed(rupees: Decimal) -> int:
    """Points required to pay `rupees` (rounded up so the customer never underpays)."""
    if rupees < 0:
        raise LoyaltyError("Amount cannot be negative")
    n = rupees / POINT_VALUE
    whole = int(n)
    return whole if n == whole else whole + 1


@dataclass
class Account:
    customer: str
    balance: int = 0
    lifetime: int = 0
    history: list[dict] = field(default_factory=list)

    @property
    def tier(self) -> str:
        return tier_for(self.lifetime)

    def earn(self, total: Decimal) -> int:
        pts = points_for_order(total, self.tier)
        self.balance += pts
        self.lifetime += pts
        self.history.append({"kind": "earn", "points": pts, "total": str(total)})
        return pts

    def redeem(self, points: int, order_total: Decimal) -> Decimal:
        if points > self.balance:
            raise LoyaltyError("Not enough points")
        rupees = redeemable_rupees(points, order_total)
        used = points_needed(rupees)
        self.balance -= used
        self.history.append({"kind": "redeem", "points": used, "rupees": str(rupees)})
        return rupees

    def expire(self, older_than_days: int = EXPIRY_DAYS) -> int:
        """Placeholder for expiry: a real version would look at the date of each earn entry."""
        if older_than_days < 1:
            raise LoyaltyError("Expiry must be at least one day")
        return 0
'''

LOYALTY_TESTS = '''"""Unit tests for app/loyalty.py (no browser needed)."""
from decimal import Decimal

import pytest

from app import loyalty


@pytest.mark.parametrize("points,tier", [(0, "Bronze"), (499, "Bronze"), (500, "Silver"), (1999, "Silver"), (2000, "Gold"),
                                         (4999, "Gold"), (5000, "Platinum"), (90000, "Platinum")])
def test_tier_thresholds(points, tier):
    assert loyalty.tier_for(points) == tier


def test_negative_points_rejected():
    with pytest.raises(loyalty.LoyaltyError):
        loyalty.tier_for(-1)


@pytest.mark.parametrize("tier,total,expected", [("Bronze", "294.99", 294), ("Silver", "294.99", 367), ("Gold", "1000.00", 1500),
                                                 ("Platinum", "99.50", 198)])
def test_points_for_order(tier, total, expected):
    assert loyalty.points_for_order(Decimal(total), tier) == expected


def test_unknown_tier():
    with pytest.raises(loyalty.LoyaltyError):
        loyalty.points_for_order(Decimal("10"), "Diamond")


def test_redeem_capped_at_half_of_order():
    assert loyalty.redeemable_rupees(10_000, Decimal("100.00")) == Decimal("50.00")


def test_redeem_small_balance():
    assert loyalty.redeemable_rupees(40, Decimal("1000.00")) == Decimal("10.00")


@pytest.mark.parametrize("rupees,points", [("10.00", 40), ("10.10", 41), ("0.00", 0), ("0.01", 1)])
def test_points_needed(rupees, points):
    assert loyalty.points_needed(Decimal(rupees)) == points


def test_account_earn_and_tier_up():
    acct = loyalty.Account("asha")
    assert acct.earn(Decimal("600.00")) == 600
    assert acct.tier == "Silver"
    assert acct.earn(Decimal("100.00")) == 125
    assert acct.balance == 725


def test_account_redeem():
    acct = loyalty.Account("ravi", balance=400, lifetime=400)
    rupees = acct.redeem(400, Decimal("1000.00"))
    assert rupees == Decimal("100.00")
    assert acct.balance == 0


def test_account_redeem_more_than_balance():
    acct = loyalty.Account("meera", balance=10, lifetime=10)
    with pytest.raises(loyalty.LoyaltyError):
        acct.redeem(11, Decimal("100.00"))


def test_expiry_validation():
    with pytest.raises(loyalty.LoyaltyError):
        loyalty.Account("x").expire(0)
'''


def sc_safe(r: Path) -> str:
    replace(r, TPL, '<title>CartCraft</title>', '<title>CartCraft Store</title>')
    replace(r, TPL, 'data-testid="page-title">CartCraft</h1>', 'data-testid="page-title">CartCraft Store</h1>')
    return "Change the page title text"


def sc_critical(r: Path) -> str:
    replace(r, PRC, 'def line_total(price: str, qty: int) -> Decimal:\n    return money(Decimal(price) * qty)',
            'def _unit_price(price: str) -> Decimal:\n    return Decimal(price)\n\n\ndef line_total(price: str, qty: int) -> Decimal:\n    return money(_unit_price(price) * qty)')
    return "Refactor pricing.line_total (no behaviour change)"


def sc_failing(r: Path) -> str:
    replace(r, PRC, '    return min(d, subtotal)', '    return d')
    return "Coupons: skip the subtotal cap (bug)"


def sc_cochange(r: Path) -> str:
    replace(r, SHIP, '    zone = RATES["zones"].get(pin[0], RATES["default"])',
            '    zone = _zone_for(pin)')
    replace(r, SHIP, 'def quote(pin: str, subtotal: str) -> dict:',
            'def _zone_for(pin: str) -> dict:\n    """Zone row for a PIN code (first digit), or the default row."""\n    return RATES["zones"].get(pin[0], RATES["default"])\n\n\ndef quote(pin: str, subtotal: str) -> dict:')
    return "Shipping: extract _zone_for (rates file and config not touched)"


def sc_hotspot(r: Path) -> str:
    text = read(r, "app/orders.py").rstrip("\n").split("\n")
    marker = text.pop() if text[-1].startswith("# rev ") else ""
    write(r, "app/orders.py", "\n".join(text) + '''


def count() -> int:
    """How many orders have been placed since the last reset."""
    return _COUNTER["n"]
''' + (marker + "\n" if marker else ""))
    return "Orders: add count() (orders.py is an often-fixed file)"


def sc_large(r: Path) -> str:
    write(r, "app/loyalty.py", LOYALTY)
    write(r, "tests/test_loyalty.py", LOYALTY_TESTS)
    replace(r, CART, 'from app.pricing import cart_totals', 'from app import loyalty\nfrom app.pricing import cart_totals')
    text = read(r, CART).rstrip("\n").split("\n")
    marker = text.pop() if text[-1].startswith("# rev ") else ""
    write(r, CART, "\n".join(text) + '''


def loyalty_preview(tier: str = "Bronze") -> dict:
    """Points the current cart would earn for a customer of the given tier."""
    from decimal import Decimal
    total = Decimal(view()["total"])
    return {"tier": tier, "points": loyalty.points_for_order(max(total, Decimal("0")), tier)}
''' + (marker + "\n" if marker else ""))
    replace(r, "app/main.py", '@app.post("/api/test/reset")',
            '@app.get("/api/loyalty/preview")\ndef loyalty_preview(tier: str = "Bronze"):\n    try:\n        return cart.loyalty_preview(tier)\n'
            '    except Exception as e:                                   # noqa: BLE001\n        raise HTTPException(400, str(e))\n\n\n@app.post("/api/test/reset")')
    replace(r, TPL, '  <p>Total: <strong id="total" data-testid="total">&#8377;0.00</strong></p>',
            '  <p>Total: <strong id="total" data-testid="total">&#8377;0.00</strong></p>\n  <p id="points-note" data-testid="points-note">Loyalty points are shown at checkout.</p>')
    return "Loyalty points module with tests, wired into cart and API"


def sc_product_bug(r: Path) -> str:
    return sc_failing(r)


def sc_flaky(r: Path) -> str:
    write(r, "tests/test_recommendations.py", '''"""A SIMULATED flaky test, for QAForge triage demos.

It behaves like a timing race that loses on every other CI run: it fails when the GitHub run number is odd and passes when it
is even, so the run history alternates pass / fail / pass / fail. Run it several times in a row (no other runs in between).
"""
import os


def test_recommendations_widget_loads():
    run = int(os.getenv("GITHUB_RUN_NUMBER", "0"))
    loaded_in_ms = 1800 if run % 2 == 0 else 2600
    assert loaded_in_ms <= 2000, f"recommendations widget took {loaded_in_ms} ms to load (limit 2000 ms)"
''')
    return "Add a simulated flaky test"


def sc_locator(r: Path) -> str:
    replace(r, TPL, '<button id="apply-coupon-btn" class="btn" type="button" onclick="applyCoupon(event)">Apply</button>',
            '<button id="coupon-apply" data-testid="apply-coupon" class="btn" type="button" onclick="applyCoupon(event)">Apply</button>')
    return "UI redesign: coupon button gets a new id and a data-testid"


def sc_env(r: Path) -> str:
    replace(r, ".github/workflows/ui-tests.yml", 'SHIPPING_URL: ""            #', 'SHIPPING_URL: "http://127.0.0.1:9"   #')
    return "CI misconfiguration: courier service address points to a dead port"


def sc_lowconf(r: Path) -> str:
    text = read(r, TESTS).rstrip("\n").split("\n")
    marker = text.pop() if text[-1].startswith("# rev ") else ""
    write(r, TESTS, "\n".join(text) + '''


def test_coupon_expired_message(page: Page, base_url: str):
    p = CartPage(page, base_url).open()
    p.add("P-100")
    p.apply_coupon_with_enter("NEWYEAR25")
    expect(p.message).to_contain_text("Coupon expired")
''' + (marker + "\n" if marker else ""))
    return "Add a test for an expired-coupon message (the app has no such message)"


def sc_rounding(r: Path) -> str:
    replace(r, PRC, "from decimal import ROUND_HALF_UP, Decimal", "from decimal import ROUND_DOWN, Decimal")
    replace(r, PRC, "rounding=ROUND_HALF_UP", "rounding=ROUND_DOWN")
    return "Money: round down instead of half up (bug)"


SCENARIOS = {
    # branch: (function, commit message, PR title, labels)
    "gate/safe-copy-change": (sc_safe, "Change the page title text", "Change page title to CartCraft Store", []),
    "gate/critical-no-ci": (sc_critical, "Refactor pricing.line_total", "Refactor pricing.line_total (critical module)", ["skip-wait"]),
    "gate/failing-test": (sc_failing, "Coupons: remove the subtotal cap", "Simplify coupon discount (breaks a test)", []),
    "gate/missing-cochange": (sc_cochange, "Shipping: extract _zone_for", "Shipping: extract _zone_for helper", []),
    "gate/large-change": (sc_large, "Add loyalty points", "Loyalty points (large change)", []),
    "gate/hotspot-file": (sc_hotspot, "Orders: add count()", "Orders: add count() (often-fixed file)", []),
    "triage/product-bug": (sc_product_bug, "Coupons: drop the cap in discount_for", "", []),
    "triage/flaky": (sc_flaky, "Add recommendations widget test", "", []),
    "triage/locator": (sc_locator, "Redesign coupon button", "", []),
    "triage/env-failure": (sc_env, "CI: point shipping at the courier test address", "", []),
    "triage/low-confidence": (sc_lowconf, "Add expired coupon message test", "", []),
    "triage/rounding-dup": (sc_rounding, "Money: round down", "", []),
}
PR_BODY = ("Scenario branch from the QAForge real-system test kit.\n\nWhat to check: open the **gate** job summary (QAForge release gate) "
           "and the Release gate page in QAForge, and compare with the table in RUNBOOK.md.")


# ------------------------------------------------------------------------------------------------ commands
def cmd_init(a) -> None:
    dest, app = Path(a.dest).resolve(), Path(a.app).resolve()
    if not (app / "app" / "pricing.py").exists():
        sys.exit(f"--app must be the cartcraft folder (no app/pricing.py in {app})")
    if dest.exists() and any(dest.iterdir()):
        sys.exit(f"{dest} exists and is not empty. Choose a new folder.")
    shutil.copytree(app, dest, ignore=IGNORE, dirs_exist_ok=True)
    git(dest, "init", "-q", "-b", "main")
    git(dest, "config", "user.name", TESTER[0])
    git(dest, "config", "user.email", TESTER[1])
    commit(dest, "Initial CartCraft app, tests and workflows", 160, AUTHORS[0])
    n = build_history(dest) + 1
    if a.remote:
        git(dest, "remote", "add", "origin", a.remote)
    for branch, (fn, msg, _title, _labels) in SCENARIOS.items():
        git(dest, "checkout", "-q", "-b", branch, "main")
        fn(dest)
        commit(dest, msg, 0, TESTER)
        git(dest, "checkout", "-q", "main")
    print(f"Built {n} history commits on main and {len(SCENARIOS)} scenario branches in {dest}")
    if a.push_main:
        git(dest, "push", "-u", "origin", "main")
        print("Pushed main.")
    cmd_list(a)


def cmd_list(a) -> None:
    dest = Path(a.dest).resolve()
    for b in SCENARIOS:
        print(f"  {b:28s} {git(dest, 'log', '-1', '--format=%h %s', b, check=False)}")


def gh(*args: str, check: bool = True) -> str:
    r = subprocess.run(["gh", *args], capture_output=True, text=True, encoding="utf-8")
    if check and r.returncode != 0:
        sys.exit(f"gh {' '.join(args)} failed:\n{r.stderr.strip()}")
    return r.stdout.strip()


def cmd_push(a) -> None:
    dest, b = Path(a.dest).resolve(), a.branch
    if b not in SCENARIOS:
        sys.exit(f"unknown branch {b}; use `list`")
    git(dest, "push", "-u", "origin", b)
    print(f"Pushed {b}.")
    if b.startswith("gate/") and not a.no_pr:
        _fn, _msg, title, labels = SCENARIOS[b]
        for lab in labels:
            gh("label", "create", lab, "--color", "BFD4F2", "--force", check=False)
        cmd = ["pr", "create", "--base", "main", "--head", b, "--title", title, "--body", PR_BODY]
        for lab in labels:
            cmd += ["--label", lab]
        print(gh(*cmd))
    elif b.startswith("triage/"):
        print("Triage branches are not PRs: the push itself starts the ui-tests workflow.")


def cmd_bump(a) -> None:
    dest = Path(a.dest).resolve()
    git(dest, "checkout", "-q", a.branch)
    p = dest / "README.md"
    p.write_text(p.read_text(encoding="utf-8").rstrip("\n") + f"\n\n<!-- bump {int(time.time())} -->\n", encoding="utf-8")
    commit(dest, f"Bump {a.branch} (new commit so the gate evaluates again)", 0, TESTER)
    git(dest, "push", "origin", a.branch)
    git(dest, "checkout", "-q", "main")
    print("New commit pushed. A new commit is a new gate evaluation: earlier overrides do not carry over.")


def cmd_rerun(a) -> None:
    b = a.branch
    for i in range(1, a.times + 1):
        before = gh("run", "list", "--workflow", "ui-tests.yml", "--branch", b, "--limit", "1", "--json", "databaseId", "--jq", ".[0].databaseId // 0")
        gh("workflow", "run", "ui-tests.yml", "--ref", b)
        print(f"[{i}/{a.times}] dispatched on {b}, waiting for the run to appear...")
        rid = before
        for _ in range(60):
            time.sleep(5)
            rid = gh("run", "list", "--workflow", "ui-tests.yml", "--branch", b, "--limit", "1", "--json", "databaseId", "--jq", ".[0].databaseId // 0")
            if rid != before:
                break
        gh("run", "watch", rid, "--exit-status", check=False)
        print(f"    run {rid} finished: {gh('run', 'view', rid, '--json', 'conclusion', '--jq', '.conclusion')}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init"); p.add_argument("--app", required=True); p.add_argument("--dest", required=True)
    p.add_argument("--remote", default=""); p.add_argument("--push-main", action="store_true"); p.set_defaults(fn=cmd_init)
    p = sub.add_parser("list"); p.add_argument("--dest", required=True); p.set_defaults(fn=cmd_list)
    p = sub.add_parser("push"); p.add_argument("--dest", required=True); p.add_argument("--no-pr", action="store_true")
    p.add_argument("branch"); p.set_defaults(fn=cmd_push)
    p = sub.add_parser("bump"); p.add_argument("--dest", required=True); p.add_argument("branch"); p.set_defaults(fn=cmd_bump)
    p = sub.add_parser("rerun"); p.add_argument("--dest", required=True); p.add_argument("branch")
    p.add_argument("--times", type=int, default=4); p.set_defaults(fn=cmd_rerun)
    a = ap.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
