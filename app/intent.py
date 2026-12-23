"""Step 1: what does the user want? Clear messages use rules, the rest go to Gemini."""
import re
from dataclasses import dataclass, field
from decimal import Decimal

from .dates import Period, find_period, month, today
from .models import Context, UserData

DATA_INTENTS = ["spending", "compare", "budget", "predict", "top", "savings", "balance", "goals", "bills"]
ALL_INTENTS = DATA_INTENTS + ["knowledge", "investment_advice", "other_user", "greeting", "thanks", "unrelated"]

CATEGORY_WORDS = {
    "Food": "food khana khane lunch dinner breakfast nashta chai snacks zomato swiggy dominos restaurant",
    "Groceries": "groceries grocery kirana ration sabzi vegetables",
    "Travel": "travel cab taxi auto petrol fuel train flight bus metro uber ola",
    "Shopping": "shopping clothes kapde amazon flipkart",
    "Rent": "rent kiraya",
    "Bills": "electricity bijli recharge wifi internet",
    "Health": "medicine dawai dawa doctor hospital health",
    "Entertainment": "entertainment movie movies netflix",
    "Education": "education books fees course",
}


@dataclass
class Plan:
    intent: str
    period: Period = field(default_factory=lambda: month(0, today()))
    category: str | None = None
    topic: str | None = None
    n: int = 5
    kind: str | None = None  # only income or only expense
    action: dict | None = None


def find_category(text: str, data: UserData) -> str | None:
    s = text.lower()
    words = set(re.findall(r"\w+", s))
    own = {x.category for x in data.transactions} | {b.category for b in data.budgets}
    # The user's own category names come first
    for c in sorted(own, key=len, reverse=True):
        if c and re.search(rf"\b{re.escape(c.lower())}\b", s):
            return c
    for c, aliases in CATEGORY_WORDS.items():
        if words & set(aliases.split()):
            return next((o for o in own if o.lower() == c.lower()), c)
    return None


def find_amount(text: str) -> Decimal | None:
    number = r"(\d[\d,]*(?:\.\d{1,2})?)\s*(k|lakh|lac)?"
    m = re.search(rf"(?:₹|\brs\.?|\binr)\s*{number}(?![\w.])", text, re.I) or re.search(rf"(?<![\w.\-]){number}(?![\w.])", text, re.I)
    if not m:
        return None
    unit = {"k": 1000, "lakh": 100000, "lac": 100000}.get((m[2] or "").lower(), 1)
    return Decimal(m[1].replace(",", "")) * unit


def _add_action(message: str, period: Period, data: UserData) -> dict | None:
    s = message.lower()
    question = re.search(r"\?|\b(how|what|did|kitn[aei]|kya|kaise|kab|kahan|batao|dikhao|show|tell|can|should)\b", s)
    command = re.search(r"^(please )?(add|record|log|save)\b|\b(add|jod|daal|likh) ?(karo|kar do|kardo|do|lo)?\b", s)
    told = re.search(r"\b(spent|paid|received|diye|liya|khaya|kiy[ae]|mil[iae]|kamaye|kharch (hue|hua|ho gaye))\b", s)
    if question or not (command or told) or re.search(r"\b(goals?|budgets?|accounts?)\b|\b(add|new) (a |new )*(bill|subscription)\b", s):
        return None
    rest = re.sub(re.escape(period.matched), " ", message, count=1, flags=re.I) if period.matched else message
    amount = find_amount(rest)
    if told and not command and amount is None:
        return None
    if command and amount is None and not re.search(r"\d|₹|\b(expense|income|transaction)\b", s):
        return None  # "add a goal" is not a transaction
    income = bool(re.search(r"\b(income|salary|received|mil[iae]|aaya|kamaya)\b", s))
    about = re.search(r"\b(?:for|on|at)\s+(.+)$", rest, re.I) or re.search(r"([^\W\d]\w*)\s+(?:par|pe|mein|me|ke liye|ka|ki)\b", rest, re.I)
    category = find_category(rest, data) or ("Salary" if "salary" in s else "Other")
    return {
        "type": "add_transaction",
        "needs_confirmation": True,
        "transaction": {
            "type": "income" if income else "expense",
            "amount": str(amount) if amount else None,
            "category": category,
            "description": (about[1].strip(" .!") if about else category)[:200],
            "date": (period.start if period.matched and period.one_day else today()).isoformat(),
        },
    }


def by_rules(message: str, data: UserData, context: Context | None = None) -> Plan | None:
    s = message.lower().strip()
    period = find_period(s)
    category = find_category(s, data)
    plan = lambda intent, **kw: Plan(intent, period, **{"category": category, **kw})
    has = lambda pattern: re.search(pattern, s)

    if has(r"\b(another|other|different|doosre|dusre|kisi aur) (user|person|bande)\b|someone else"):
        return plan("other_user")
    if action := _add_action(message, period, data):
        return plan("add", action=action)
    if has(r"^(hi|hii+|hello|hey|namaste|namaskar)\b[\s!.]*$"):
        return plan("greeting")
    if has(r"^(thanks?|thank you|thx|shukriya|dhanyavaa?d)\b"):
        return plan("thanks")
    if has(r"\b(stocks?|shares?|mutual funds?|sip|crypto|bitcoin|invest\w*|nivesh|income tax|tax (bachao|save|saving))\b") and not has(r"\b(spent|spend|kharch\w*)\b"):
        return plan("investment_advice")
    if has(r"\b(how (do|can|to|should)|kaise(?! (chal|hai))|kya hot[ai]|explain|samjha\w*|matlab|meaning|fraud|scam|otp)\b|\bwhat (is|are) (?!my|the total|total)|\b(add|create|new) (a |new )*(goal|budget|account|bill|subscription)\b"):
        return plan("knowledge")
    if has(r"\b(predict|forecast|estimate|andaza|next month|agle mahine)\b"):
        return plan("predict")
    if has(r"\b(compare|versus|vs|tulna|mukable)\b"):
        return plan("compare")
    if has(r"\b(budgets?|overspend\w*|limit)\b"):
        return plan("budget")
    where = has(r"\b(kahan|where|which category|kis category)\b") and has(r"\b(spen[dt]\w*|kharch\w*|expenses?)\b")
    if not where and has(r"\b(highest|biggest|largest|top|sabse (bada|bade|badi|zyada))\b"):
        n = re.search(r"\b(\d{1,2})\b", s.replace(period.matched, " ") if period.matched else s)
        kind = "expense" if has(r"\b(expenses?|spen[dt]\w*|kharch\w*)\b") else "income" if has(r"\bincome\b") else None
        return plan("top", kind=kind, n=min(max(int(n[1]) if n else 5, 1), 20))
    if has(r"\b(goals?|target|lakshya)\b"):
        return plan("goals")
    if has(r"\b(savings?|bachat|bachaya|bachaye|saved|bacha sakt\w*)\b"):
        return plan("savings")
    if has(r"\b(upcoming|due|subscriptions?)\b|\bbills?\b") and not has(r"\b(spent|spend|kharch\w*)\b"):
        named = next((b.name for b in data.bills if b.name and b.name.lower() in s), None)
        return plan("bills", topic=named)
    if has(r"\b(balance|kitna paisa|kitne paise)\b") and not has(r"\bkharch\w*"):
        return plan("balance")
    if has(r"\b(spend|spent|spending|pay|paid|expenses?|kharch\w*)\b"):
        rest = s.replace(period.matched, " ") if period.matched else s
        t = re.search(r"\bon\s+([^?.!]+)", rest) or re.search(r"([\w ]+?)\s+(?:par|pe)\b", rest)
        topic = re.sub(r"\b(ma?in|maine|me|mein|ka|ki|ke|aur|mera|meri|total|the|my)\b", " ", t[1]).strip() if t else None
        topic = re.sub(r"\s+", " ", topic) if topic else None
        # "zomato" must mean Zomato only, not the whole Food category
        if topic and any(topic in x.description.lower() for x in data.transactions) and topic != (category or "").lower():
            return plan("spending", category=None, topic=topic)
        return plan("spending", topic=None if category else topic)

    # Follow-up such as "aur last month?" or "and travel?"
    if context and context.intent in DATA_INTENTS and len(s.split()) <= 6 and (period.matched or category):
        return Plan(context.intent, period if period.matched else find_period(context.period or ""),
                    category or context.category, None if category else context.topic)
    return None


def detect(message: str, data: UserData, context: Context | None, llm) -> Plan:
    if plan := by_rules(message, data, context):
        return plan
    try:
        g = llm.classify(message, ALL_INTENTS)
    except Exception as e:
        print("Gemini classify failed:", type(e).__name__)
        return Plan("unclear")
    if g.get("intent") not in ALL_INTENTS:  # never trust model output blindly
        return Plan("unclear")
    own = {x.category for x in data.transactions}
    return Plan(g["intent"], find_period(f"{message} {g.get('period', '')}"), g.get("category") if g.get("category") in own else find_category(message, data))
