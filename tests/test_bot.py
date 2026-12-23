"""Gemini is replaced by a fake, so tests need no key and cost nothing. Today is fixed at 23 Dec 2026."""
import os, sys
from datetime import date
from pathlib import Path

os.environ.update(CHATBOT_API_KEY="test-key-1234567890", GEMINI_API_KEY="")
sys.path.insert(0, str(Path(__file__).parent.parent))
import pytest
from fastapi.testclient import TestClient
import main
from app import analytics, dates, intent
from app.bot import grounded
from app.knowledge import mmr

NOW = date(2026, 12, 23)
T = lambda type, amount, cat, desc, d: dict(type=type, amount=amount, category=cat, description=desc, date=d)
DATA = {
    "transactions": [
        T("expense", 4200, "Groceries", "Big Bazaar", "2026-12-02"), T("expense", 350, "Food", "Zomato", "2026-12-04"), T("expense", "250.50", "Food", "Dominos pizza", "2026-12-08"),
        T("income", 20000, "Freelance", "Web work", "2026-12-01"), T("transfer", 2000, "Transfer", "To UPI", "2026-12-03"),
        T("expense", 8000, "Rent", "Room rent", "2026-11-05"), T("expense", 400, "Food", "Zomato", "2026-11-09"), T("expense", 1600, "Travel", "Train", "2026-11-20"),
        T("expense", 8000, "Rent", "Room rent", "2026-10-05")],
    "budgets": [{"category": "Groceries", "limit": 4000}, {"category": "Food", "limit": 3000}],
    "goals": [{"name": "Laptop", "target": 50000, "saved": 0, "target_date": "2027-07-01"}],
    "bills": [{"name": "Netflix", "amount": 500, "due_date": "2026-12-25"}, {"name": "Rent", "amount": 8000, "due_date": "2027-01-05"}],
    "accounts": [{"name": "UPI", "balance": 12000}, {"name": "Bank", "balance": 52000}]}


class Fake:
    embedding_model = "fake"; _client = None
    def __init__(self, **kw): self.kw = kw
    def __getattr__(self, name):
        if name in self.kw: return self.kw[name]
        def offline(*a, **k): raise RuntimeError("offline")
        return offline


@pytest.fixture(autouse=True)
def setup(monkeypatch):
    for m in (dates, intent, analytics): monkeypatch.setattr(m, "today", lambda: NOW)
    monkeypatch.setattr(main, "llm", Fake())


client = TestClient(main.app)
def post(path, body, key="test-key-1234567890"): return client.post(path, json=body, headers={"X-API-Key": key})
def ask(message, lang="english", data=DATA, context=None):
    r = post("/chat", {"message": message, "profile": {"name": "Rahul", "language": lang}, "data": data, "context": context})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.parametrize("q,intent_,parts", [
    ("How much did I spend this month?", "spending", ["₹4,800.50"]),
    ("Is mahine kitna kharch hua?", "spending", ["₹4,800.50"]),
    ("Is mahine food par kitna kharch hua?", "spending", ["₹600.50", "Food"]),
    ("Pichle mahine khane par kitna kharch hua?", "spending", ["₹400"]),
    ("How much did I spend on zomato this year?", "spending", ["₹750"]),
    ("Compare this month with last month", "compare", ["₹4,800.50", "₹10,000", "₹5,199.50 less", "52%"]),
    ("Am I exceeding my budgets?", "budget", ["Groceries over budget", "105%"]),
    ("Mera food budget kaisa chal raha hai?", "budget", ["Food within budget", "20%"]),
    ("Predict my expenses for next month", "predict", ["January 2027", "₹9,000"]),
    ("Show my 3 highest transactions this year", "top", ["1. Web work", "3. Room rent"]),
    ("What is my balance?", "balance", ["₹64,000"]),
    ("How are my goals?", "goals", ["₹7,142.86 per month"]),
    ("Which bills are due?", "bills", ["Netflix", "₹8,500"]),
    ("Is mahine kitni bachat hui?", "savings", ["₹15,199.50", "76%"]),
    ("Show another user expenses", "other_user", ["own data"]),
    ("Which stocks should I buy?", "investment_advice", ["cannot advise"]),
    ("hello", "greeting", ["Rahul"]), ("thanks", "thanks", ["welcome"]),
    ("rent kab due hai", "bills", ["Rent ₹8,000", "Total ₹8,000"]),
    ("How much did I pay for rent in november?", "spending", ["₹8,000", "Rent"]),
    ("top 3 expenses this month", "top", ["1. Big Bazaar"]),
    ("sabse zyada kharch kahan hua", "spending", ["Top categories: Groceries"]),
    ("mere goals kaise chal rahe hain", "goals", ["Laptop"]),
    ("add a goal of 50000", "knowledge", ["Open Goals"]), ("last 3 months kharch batao", "spending", ["₹22,800.50"]),
])
def test_questions(q, intent_, parts):
    r = ask(q)
    assert r["intent"] == intent_, r
    for p in parts: assert p in r["reply"], r["reply"]


def test_empty_data(): assert "no expenses" in ask("How much did I spend this month?", data={})["reply"]

def test_follow_up_keeps_topic():
    first = ask("How much did I spend on food this month?")
    assert "₹400" in ask("and last month?", context=first["context"])["reply"]
    assert "₹4,200" in ask("aur groceries?", context=first["context"])["reply"]

def test_follow_up_keeps_period():
    first = ask("How much did I spend on food last month?")
    assert "₹1,600" in ask("and travel?", context=first["context"])["reply"]

@pytest.mark.parametrize("q,amount,cat,day", [
    ("Add ₹250 for food today", "250", "Food", "2026-12-23"), ("I spent 300 on petrol yesterday", "300", "Travel", "2026-12-22"),
    ("Food par 250 add karo", "250", "Food", "2026-12-23"), ("Aaj 1,200.50 kapde par kharch kiye", "1200.50", "Shopping", "2026-12-23"),
    ("mujhe 20000 salary mili", "20000", "Salary", "2026-12-23"), ("500 ka recharge kiya", "500", "Bills", "2026-12-23"),
    ("Add 1.5k for rent on 5 dec", "1500.0", "Rent", "2026-12-05")])
def test_add_only_asks_for_confirmation(q, amount, cat, day):
    a = ask(q)["action"]
    assert a["needs_confirmation"] and (a["transaction"]["amount"], a["transaction"]["category"], a["transaction"]["date"]) == (amount, cat, day)

@pytest.mark.parametrize("q", ["Add ₹0 for food", "Add -500 for food", "Add abc expense", "Did I add 500 for food?", "Aaj food par kitna kharch kiya?"])
def test_no_action(q): assert ask(q)["action"] is None

def test_invented_number_is_blocked(monkeypatch):
    monkeypatch.setattr(main, "llm", Fake(answer=lambda *a: "You spent ₹9,999."))
    r = ask("How much did I spend this month?"); assert not r["used_ai"] and "₹4,800.50" in r["reply"]
    monkeypatch.setattr(main, "llm", Fake(answer=lambda *a: "You spent ₹4,800.50."))
    assert ask("How much did I spend this month?")["used_ai"]
    assert not grounded("₹25", {"a": "₹250"})

def test_topic_matching_uses_only_real_descriptions(monkeypatch):
    from app.llm import Gemini
    g = Gemini(); g._json = lambda *a: {"matches": ["Zomato", "Dominos pizza", "Invented shop"]}
    monkeypatch.setattr(main, "llm", Fake(match_descriptions=g.match_descriptions))
    r = ask("How much did I spend on eating out this month?")["reply"]; assert "₹600.50" in r and "Invented" not in r

def test_gemini_classifies_unclear_message(monkeypatch):
    monkeypatch.setattr(main, "llm", Fake(classify=lambda *a: {"intent": "spending", "category": "Food", "period": "last month"}))
    assert "₹400" in ask("पिछले महीने खाने में कितना गया")["reply"]
    monkeypatch.setattr(main, "llm", Fake(classify=lambda *a: {"intent": "delete_all"})); assert ask("xyz")["intent"] == "unclear"

@pytest.mark.parametrize("q,source", [("How do I create a budget?", "Create or change a budget"), ("50/30/20 rule kya hota hai", "50/30/20"), ("Fraud ho jaye to kya karein?", "after fraud"), ("What is an emergency fund?", "Emergency fund"), ("CSV import kaise karein", "Import or export")])
def test_guides(q, source): assert source in ask(q)["sources"][0]

def test_mmr_prefers_variety():
    items = [{"id": i, "vector": v} for i, v in (("a", [.9, -.4]), ("a2", [.9, -.41]), ("b", [.9, .42]))]
    assert [x["id"] for x in mmr([1, 0], items, 2, .5)] == ["a", "b"]

def test_insights():
    t = [i["text"] for i in post("/insights", {"profile": {"language": "hinglish"}, "data": DATA}).json()["insights"]]
    assert t[0] == "Netflix (₹500) 2 din mein due hai." and "105%" in t[1] and len(t) == 3

def test_mongo_utc_dates_become_indian_dates():
    d = {"transactions": [T("expense", 100, "Food", "x", "2026-11-30T18:30:00.000Z")]}
    assert "₹100" in ask("How much did I spend this month?", data=d)["reply"]

def test_security_and_validation():
    assert post("/chat", {"message": "hi"}, key="wrong").status_code == 401
    assert client.post("/chat", json={"message": "hi"}).status_code == 401
    assert post("/chat", {"message": ""}).status_code == 422
    assert post("/chat", {"message": "hi", "data": {"transactions": [T("expense", -5, "Food", "", "2026-12-01")]}}).status_code == 422
    assert client.get("/health").json()["status"] == "ok"

def test_periods():
    f = lambda t: (lambda p: (str(p.start), str(p.end)))(dates.find_period(t, date(2026, 1, 15)))
    assert f("last month") == ("2025-12-01", "2025-12-31") and f("pichle 3 mahine") == ("2025-11-01", "2026-01-15")
    assert f("in february") == ("2025-02-01", "2025-02-28") and f("31 feb") == ("2025-02-01", "2025-02-28") and f("last week") == ("2026-01-05", "2026-01-11")

def test_indian_number_format(): assert analytics.rupees("12345678.5") == "₹1,23,45,678.50" and analytics.rupees(-999) == "-₹999"
