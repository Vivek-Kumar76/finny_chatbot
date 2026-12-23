"""The full pipeline: message -> intent -> calculation or document search -> Gemini -> number check -> reply."""
import json
import re
from decimal import Decimal

from . import analytics
from .analytics import rupees, say
from .intent import detect
from .models import ChatReply, ChatRequest, Context

NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def grounded(reply: str, facts) -> bool:
    """True if every number in the reply is also in the facts. This blocks invented figures."""
    values = lambda s: {Decimal(n.replace(",", "")) for n in NUMBER.findall(s)}
    return values(reply) <= values(json.dumps(facts, ensure_ascii=False))


def write(llm, message, facts, profile, fallback):
    try:
        reply = llm.answer(message, facts, profile)
        if reply and grounded(reply, facts):
            return reply, True
        print("Gemini reply rejected: empty, or it had a figure that is not in the facts")
    except Exception as e:
        print("Gemini answer failed:", type(e).__name__)
    return fallback, False


def fixed(intent, p):
    help_en = 'Try "How much did I spend this month?", "Am I over budget?" or "Add ₹250 for food today".'
    help_hi = '"Is mahine kitna kharch hua?", "Budget kaisa chal raha hai?" ya "Food par 250 add karo" poochh kar dekhiye.'
    hello = f"{'Namaste' if p.language != 'english' else 'Hi'}{' ' + p.name if p.name else ''}! "
    return {
        "greeting": say(p, hello + "I am Finny. " + help_en, hello + "Main Finny hoon. " + help_hi),
        "thanks": say(p, "You are welcome!", "Khushi hui madad karke!"),
        "other_user": say(p, "I can only see your own data.", "Main sirf aapka apna data dekh sakta hoon."),
        "investment_advice": say(p, "I cannot advise on investments or tax. A registered adviser can help. I can show your savings or goals.",
                                 "Main investment ya tax ki salah nahi de sakta, iske liye registered adviser se baat karein. Aapki savings ya goals zaroor dikha sakta hoon."),
        "unrelated": say(p, "I can only help with your money and this app. " + help_en, "Main sirf aapke paise aur is app se jude sawalon mein madad kar sakta hoon. " + help_hi),
        "unclear": say(p, "I did not understand that. " + help_en, "Ye samajh nahi aaya. " + help_hi),
    }.get(intent)


def reply_to(req: ChatRequest, llm, knowledge) -> ChatReply:
    p, data, message = req.profile, req.data, req.message.strip()
    plan = detect(message, data, req.context, llm)

    if text := fixed(plan.intent, p):
        return ChatReply(reply=text, intent=plan.intent)

    if plan.intent == "add":
        t = plan.action["transaction"]
        if not t["amount"] or not 0 < Decimal(t["amount"]) <= 10**10:
            return ChatReply(intent="add", reply=say(p, 'Please give an amount above zero, for example "Add ₹250 for food today".', 'Zero se zyada amount batayein, jaise "Food par 250 add karo".'))
        amount = rupees(t["amount"])
        return ChatReply(intent="add", action=plan.action, reply=say(p,
            f"Add {t['type']} of {amount} under {t['category']} for {t['date']}?", f"{amount} ka {t['type']} {t['category']} mein, date {t['date']}, add kar doon?"))

    if plan.intent == "knowledge":
        chunks = knowledge.search(message, llm)
        if not chunks:
            return ChatReply(intent="knowledge", reply=say(p, "I could not find this in my guides.", "Ye mujhe apni guides mein nahi mila."))
        facts = {"guides": [{"title": c["title"], "text": c["text"]} for c in chunks]}
        reply, ai = write(llm, message, facts, p, chunks[0]["text"])
        return ChatReply(reply=reply, intent="knowledge", used_ai=ai, sources=[f"{c['file']}: {c['title']}" for c in chunks])

    descriptions = None
    if plan.intent == "spending" and plan.topic:
        found = {t.description for t in analytics.expenses(data, plan.period) if t.description}
        descriptions = {d for d in found if plan.topic in d.lower()}
        if not descriptions and found:
            try:
                descriptions = llm.match_descriptions(plan.topic, sorted(found)[:300])
            except Exception as e:
                print("Gemini topic match failed:", type(e).__name__)
                return ChatReply(intent="spending", reply=say(p, f'I could not match "{plan.topic}" right now. Try a category name.', f'"{plan.topic}" abhi match nahi kar paya. Category ka naam likh kar dekhiye.'))
    if plan.intent == "spending":
        facts, text = analytics.spending(data, p, plan, descriptions)
    else:
        facts, text = analytics.HANDLERS[plan.intent](data, p, plan)
    reply, ai = write(llm, message, facts, p, text) if facts and p.language == "hindi" else (text, False)
    return ChatReply(reply=reply, intent=plan.intent, used_ai=ai,
                     context=Context(intent=plan.intent, category=plan.category, topic=plan.topic, period=plan.period.matched[:60] or None))