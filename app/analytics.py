"""Step 2: all arithmetic happens here, in Python. Gemini never calculates.

Each function returns (facts, text). Facts go to Gemini. Text is the reply when Gemini is unavailable.
"""
from collections import defaultdict
from datetime import date, timedelta
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal

from .dates import Period, month, today
from .models import Profile, UserData


def rupees(n) -> str:
    """12345678.5 -> ₹1,23,45,678.50 (Indian grouping)."""
    n = Decimal(n).quantize(Decimal("0.01"), ROUND_HALF_UP)
    whole, paise = f"{abs(n):.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return ("-" if n < 0 else "") + "₹" + ",".join([*groups, tail]) + ("" if paise == "00" else f".{paise}")


def pct(part, whole) -> int:
    return int((Decimal(part) / Decimal(whole) * 100).quantize(Decimal(1), ROUND_HALF_UP))


def say(profile: Profile, english: str, hinglish: str) -> str:
    return english if profile.language == "english" else hinglish


def expenses(data: UserData, p: Period, category=None, descriptions=None):
    """Transfers are left out: moving money between accounts is not spending."""
    return [t for t in data.transactions if t.type == "expense" and p.start <= t.date <= p.end
            and (category is None or t.category.lower() == category.lower())
            and (descriptions is None or t.description in descriptions)]


def total(items) -> Decimal:
    return sum((t.amount for t in items), Decimal(0))


def usual(data: UserData, category=None) -> tuple[Decimal, int]:
    """Average of the last 3 full months, counting only months that have any expense."""
    months = [month(-i, today()) for i in (1, 2, 3)]
    active = [m for m in months if expenses(data, m)]
    return (sum(total(expenses(data, m, category)) for m in active) / len(active), len(active)) if active else (Decimal(0), 0)


def spending(data, profile, plan, descriptions=None):
    p, about = plan.period, plan.topic or plan.category
    items = expenses(data, p, None if descriptions is not None else plan.category, descriptions)
    if not items:
        return {"period": p.label, "about": about, "result": "no expenses found"}, say(profile,
            f"I found no {about + ' ' if about else ''}expenses for {p.label}.", f"{p.label} mein {about + ' ka ' if about else ''}koi kharch nahi mila.")
    amount = total(items)
    facts = {"period": p.label, "about": about or "all categories", "total_spent": rupees(amount), "transactions": len(items)}
    en, hi = f"You spent {rupees(amount)}{' on ' + about if about else ''} in {p.label}.", f"{p.label} mein {about + ' par ' if about else ''}{rupees(amount)} kharch hue."
    if descriptions is not None:
        facts["matched_descriptions"] = sorted(descriptions)[:5]
        en, hi = en + f" I counted: {', '.join(sorted(descriptions)[:5])}.", hi + f" Isme gine: {', '.join(sorted(descriptions)[:5])}."
    elif not plan.category:
        groups = defaultdict(Decimal)
        for t in items:
            groups[t.category] += t.amount
        top = sorted(groups.items(), key=lambda x: -x[1])[:3]
        facts["top_categories"] = {c: rupees(a) for c, a in top}
        listed = ", ".join(f"{c} {rupees(a)}" for c, a in top)
        en, hi = en + f" Top categories: {listed}.", hi + f" Sabse zyada: {listed}."
    # Personal touch: compare with this user's own normal month
    if descriptions is None and p.start == month(0, today()).start and not p.one_day:
        avg, n = usual(data, plan.category)
        if n and avg:
            facts["usual_full_month"] = {"average": rupees(avg), "months_used": n, "note": "current month may not be complete"}
            if amount > avg:
                facts["above_usual_by"] = f"{pct(amount - avg, avg)}%"
                en += f" That is already {pct(amount - avg, avg)}% above your usual month ({rupees(avg)})."
                hi += f" Ye aapke usual mahine ({rupees(avg)}) se {pct(amount - avg, avg)}% zyada hai."
    return facts, say(profile, en, hi)


def compare(data, profile, plan):
    now, before = month(0, today()), month(-1, today())
    a, b = total(expenses(data, now, plan.category)), total(expenses(data, before, plan.category))
    diff, about = abs(a - b), plan.category or "all categories"
    change = f"{pct(diff, b)}%" if b else "not available"
    facts = {"about": about, "this_month_so_far": {now.label: rupees(a)}, "last_month": {before.label: rupees(b)},
             "difference": rupees(diff), "direction": "more" if a > b else "less" if a < b else "same", "change": change}
    extra = f" ({change})" if b else ""
    return facts, say(profile,
        f"So far in {now.label} you spent {rupees(a)}, against {rupees(b)} in {before.label}. That is {rupees(diff)} {'more' if a > b else 'less'}{extra}." if diff else f"Both months are equal at {rupees(a)}.",
        f"{now.label} mein ab tak {rupees(a)} kharch hue, {before.label} mein {rupees(b)} the. Yaani {rupees(diff)} {'zyada' if a > b else 'kam'}{extra}." if diff else f"Dono mahine barabar hain: {rupees(a)}.")


def budget_rows(data, p: Period):
    key, rows = p.start.strftime("%Y-%m"), {}
    for b in sorted(data.budgets, key=lambda b: b.month is not None):  # a budget for this exact month wins
        if b.limit > 0 and b.month in (None, key):
            spent = total(expenses(data, month(0, p.start), b.category))
            rows[b.category.lower()] = {"category": b.category, "spent": spent, "limit": b.limit, "used": pct(spent, b.limit),
                "status": "over" if spent > b.limit else "near limit" if spent * 10 >= b.limit * 8 else "within"}
    return sorted(rows.values(), key=lambda r: -r["used"])


def budget(data, profile, plan):
    label = month(0, plan.period.start).label
    rows = [r for r in budget_rows(data, plan.period) if not plan.category or r["category"].lower() == plan.category.lower()]
    if not rows:
        return {"month": label, "result": "no budget set"}, say(profile, f"You have no matching budget for {label}.", f"{label} ke liye aisa koi budget set nahi hai.")
    show = [{**r, "spent": rupees(r["spent"]), "limit": rupees(r["limit"]), "used": f"{r['used']}%",
             "left" if r["spent"] <= r["limit"] else "over_by": rupees(abs(r["limit"] - r["spent"]))} for r in rows]
    flagged = [r for r in show if r["status"] != "within"] or (show if plan.category else [])
    word = {"over": ("over budget", "budget se upar"), "near limit": ("near the limit", "limit ke kareeb"), "within": ("within budget", "budget ke andar")}
    line = lambda i: " ".join(f"{r['category']} {word[r['status']][i]}: {r['spent']} / {r['limit']} ({r['used']})." for r in flagged)
    return {"month": label, "budgets": show}, say(profile, line(0) or f"All your budgets are within limits for {label}.", line(1) or f"{label} mein aapke saare budget limit ke andar hain.")


def predict(data, profile, plan):
    nxt = month(1, today())
    avg, n = usual(data)
    due = [b for b in data.bills if b.due_date <= nxt.end and b.due_date >= nxt.start]
    bills = sum((b.amount for b in due), Decimal(0))
    if not n and not due:
        return {"result": "not enough history"}, say(profile, "I need at least one full past month of expenses to estimate.", "Andaza lagane ke liye kam se kam ek poore mahine ka kharch chahiye.")
    guess = max(avg, bills)  # bills are normally already inside past spending, so they are not added again
    return {"month": nxt.label, "estimate": rupees(guess), "average_of_past_months": rupees(avg), "months_used": n, "bills_due": rupees(bills), "note": "only an estimate"}, say(profile,
        f"My estimate for {nxt.label} is about {rupees(guess)}, from {n} past month(s) and {rupees(bills)} of bills due. It is only an estimate.",
        f"{nxt.label} ka andaza lagbhag {rupees(guess)} hai, {n} pichhle mahine aur {rupees(bills)} ke due bills ke hisaab se. Ye sirf andaza hai.")


def top(data, profile, plan):
    p = plan.period
    items = sorted((t for t in data.transactions if t.type != "transfer" and plan.kind in (None, t.type) and p.start <= t.date <= p.end and (not plan.category or t.category.lower() == plan.category.lower())), key=lambda t: (-t.amount, -t.date.toordinal()))[:plan.n]
    if not items:
        return {"period": p.label, "result": "no transactions"}, say(profile, f"No transactions in {p.label}.", f"{p.label} mein koi transaction nahi hai.")
    lines = "\n".join(f"{i}. {t.description or t.category} ({t.type}, {t.date}): {rupees(t.amount)}" for i, t in enumerate(items, 1))
    return None, say(profile, f"Your top {len(items)} in {p.label}:\n", f"{p.label} ke top {len(items)}:\n") + lines  # exact list, no AI needed


def savings(data, profile, plan):
    p = plan.period
    earned = total(t for t in data.transactions if t.type == "income" and p.start <= t.date <= p.end)
    spent = total(expenses(data, p))
    if not earned:
        return {"period": p.label, "result": "no income recorded", "expenses": rupees(spent)}, say(profile, f"No income is recorded for {p.label}, so I cannot work out savings.", f"{p.label} mein income record nahi hai, isliye savings nahi nikal sakta.")
    kept = earned - spent
    return {"period": p.label, "income": rupees(earned), "expenses": rupees(spent), "net_savings": rupees(kept), "savings_rate": f"{pct(kept, earned)}%"}, say(profile,
        f"In {p.label} you earned {rupees(earned)} and spent {rupees(spent)}. Net savings: {rupees(kept)} ({pct(kept, earned)}%).",
        f"{p.label} mein income {rupees(earned)} aur kharch {rupees(spent)} raha. Bachat: {rupees(kept)} ({pct(kept, earned)}%).")


def balance(data, profile, plan):
    if not data.accounts:
        return {"result": "no accounts"}, say(profile, "You have not added an account yet.", "Aapne abhi koi account add nahi kiya hai.")
    t = rupees(sum(a.balance for a in data.accounts))
    parts = {a.name: rupees(a.balance) for a in data.accounts}
    listed = ", ".join(f"{k} {v}" for k, v in parts.items())
    return {"total_balance": t, "accounts": [{"name": a.name, "balance": rupees(a.balance)} for a in data.accounts]}, say(profile, f"Your total balance is {t}: {listed}.", f"Aapka total balance {t} hai: {listed}.")


def goal_rows(data):
    now, rows = today(), []
    for g in data.goals:
        left = max(g.target - g.saved, Decimal(0))
        row = {"name": g.name, "saved": rupees(g.saved), "target": rupees(g.target), "remaining": rupees(left), "progress": f"{pct(g.saved, g.target) if g.target else 100}%"}
        if left and g.target_date:
            if g.target_date < now:
                row["status"] = "target date has passed"
            else:
                months = max((g.target_date.year - now.year) * 12 + g.target_date.month - now.month, 1)
                row |= {"target_date": g.target_date.isoformat(), "months_left": months, "needed_per_month": rupees((left / months).quantize(Decimal("0.01"), ROUND_CEILING))}
        elif not left:
            row["status"] = "complete"
        rows.append(row)
    return rows


def goals(data, profile, plan):
    rows = goal_rows(data)
    if not rows:
        return {"result": "no goals"}, say(profile, "You have not set a savings goal yet.", "Aapne abhi koi savings goal nahi banaya hai.")
    def line(r, en):
        base = f"{r['name']}: {r['saved']} / {r['target']} ({r['progress']})"
        if "needed_per_month" in r:
            base += f", save {r['needed_per_month']} per month" if en else f", har mahine {r['needed_per_month']} bachane honge"
        elif "status" in r:
            base += {"complete": ", complete" if en else ", poora ho gaya"}.get(r["status"], ", target date has passed" if en else ", target date nikal chuki hai")
        return base + "."
    return {"goals": rows}, say(profile, " ".join(line(r, True) for r in rows), " ".join(line(r, False) for r in rows))


def upcoming(data, days=31):
    return sorted((b for b in data.bills if today() <= b.due_date <= today() + timedelta(days)), key=lambda b: b.due_date)


def bills(data, profile, plan):
    rows = [b for b in upcoming(data) if not plan.topic or b.name.lower() == plan.topic.lower()]
    if not rows:
        return {"result": "no bills due in the next 31 days"}, say(profile, f"{plan.topic or 'No bill'} is {'not ' if plan.topic else ''}due in the next 31 days.", f"Agle 31 din mein {plan.topic or 'koi bill'} due nahi hai.")
    listed = ", ".join(f"{b.name} {rupees(b.amount)} ({b.due_date})" for b in rows)
    t = rupees(sum(b.amount for b in rows))
    return {"next_31_days_total": t, "bills": [{"name": b.name, "amount": rupees(b.amount), "due": b.due_date.isoformat()} for b in rows]}, say(profile, f"Due in the next 31 days: {listed}. Total {t}.", f"Agle 31 din mein due: {listed}. Total {t}.")


def insights(data, profile) -> list[dict]:
    """Up to three useful things to show when the chat opens, most urgent first."""
    out = []
    for b in upcoming(data, 5):
        d = (b.due_date - today()).days
        out.append({"type": "bill", "text": say(profile, f"{b.name} ({rupees(b.amount)}) is due {'today' if d == 0 else f'in {d} day(s)'}.", f"{b.name} ({rupees(b.amount)}) {'aaj' if d == 0 else f'{d} din mein'} due hai.")})
    for r in budget_rows(data, month(0, today())):
        if r["status"] != "within":
            out.append({"type": "budget", "text": say(profile, f"{r['category']} budget is {r['used']}% used.", f"{r['category']} ka {r['used']}% budget use ho chuka hai.")})
    now = month(0, today())
    for c in sorted({t.category for t in expenses(data, now)}):
        avg, n = usual(data, c)
        amount = total(expenses(data, now, c))
        if n and avg and amount > avg * Decimal("1.2"):
            out.append({"type": "trend", "text": say(profile, f"{c} spending is {pct(amount - avg, avg)}% above your usual month.", f"{c} ka kharch aapke usual mahine se {pct(amount - avg, avg)}% zyada hai.")})
    for r in goal_rows(data):
        if "needed_per_month" in r:
            out.append({"type": "goal", "text": say(profile, f"Save {r['needed_per_month']} a month to reach '{r['name']}' on time.", f"'{r['name']}' time par poora karne ke liye har mahine {r['needed_per_month']} bachayein.")})
    return out[:3]


HANDLERS = {"spending": spending, "compare": compare, "budget": budget, "predict": predict, "top": top, "savings": savings, "balance": balance, "goals": goals, "bills": bills}
