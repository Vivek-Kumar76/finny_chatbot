"""Turns 'last month', 'pichle mahine' or '5 dec' into a date range. All dates are Indian time."""
import re
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]
_ANY_MONTH = "|".join(m if m == "may" else f"{m}|{m[:3]}" for m in MONTHS) + "|sept"


@dataclass
class Period:
    start: date
    end: date
    label: str
    matched: str = ""  # the words found in the message; empty when we used the default

    @property
    def one_day(self):
        return self.start == self.end


def today() -> date:
    return datetime.now(IST).date()


def month(offset: int, now: date, matched: str = "") -> Period:
    i = now.year * 12 + now.month - 1 + offset
    y, m = i // 12, i % 12 + 1
    return Period(date(y, m, 1), date(y, m, monthrange(y, m)[1]), f"{MONTHS[m - 1].title()} {y}", matched)


def _month_no(word: str) -> int:
    return next(i for i, m in enumerate(MONTHS, 1) if m.startswith(word[:3]))


def find_period(text: str, now: date | None = None) -> Period:
    now, s = now or today(), text.lower()
    day = lambda n: now - timedelta(days=n)
    monday = day(now.weekday())
    month_word = r"(?:month|mahin[ea]|maheen[ea])"
    last, this = r"(?:last|previous|pichh?l[ea]|gaye)", r"(?:this|current|iss?)"
    rules = [
        (r"\b(?:day before yesterday|parso)\b", lambda m: Period(day(2), day(2), day(2).isoformat())),
        (r"\b(?:yesterday|kal)\b", lambda m: Period(day(1), day(1), day(1).isoformat())),
        (r"\b(?:today|aaj)\b", lambda m: Period(now, now, now.isoformat())),
        (rf"\b{last} (\d{{1,3}}) (?:days|din)\b", lambda m: Period(day(max(int(m[1]), 1) - 1), now, f"last {m[1]} days")),
        (rf"\b{last} (\d{{1,2}}) (?:months|{month_word})\b", lambda m: Period(month(1 - max(int(m[1]), 1), now).start, now, f"last {m[1]} months")),
        (rf"\b{this} (?:week|haft[ea])\b", lambda m: Period(monday, now, "this week")),
        (rf"\b{last} (?:week|haft[ea])\b", lambda m: Period(monday - timedelta(7), monday - timedelta(1), "last week")),
        (rf"\b{this} {month_word}\b", lambda m: month(0, now)),
        (rf"\b{last} {month_word}\b", lambda m: month(-1, now)),
        (rf"\b{this} (?:year|saal)\b", lambda m: Period(date(now.year, 1, 1), date(now.year, 12, 31), str(now.year))),
        (rf"\b{last} (?:year|saal)\b", lambda m: Period(date(now.year - 1, 1, 1), date(now.year - 1, 12, 31), str(now.year - 1))),
        (rf"\b(\d{{1,2}})(?:st|nd|rd|th)? ({_ANY_MONTH})\b", lambda m: _single_day(int(m[1]), _month_no(m[2]), now)),
        # "may" is also a normal word, so it needs "in"/"mein" next to it
        (rf"\b(?:in )?(?!may\b)({_ANY_MONTH})(?: (20\d\d))?\b", lambda m: _named_month(m[1], m[2], now)),
        (r"\b(?:in )(may)(?: (20\d\d))?\b", lambda m: _named_month(m[1], m[2], now)),
        (r"\b(may)(?: (20\d\d))? (?:mein|me)\b", lambda m: _named_month(m[1], m[2], now)),
    ]
    for pattern, build in rules:
        if (m := re.search(pattern, s)) and (p := build(m)):
            p.matched = m[0]
            return p
    return month(0, now)


def _named_month(word, year, now):
    n = _month_no(word)
    y = int(year) if year else now.year - (n > now.month)  # a month still to come means last year
    return month(0, date(y, n, 1))


def _single_day(d, n, now):
    try:
        found = date(now.year - ((n, d) > (now.month, now.day)), n, d)
    except ValueError:
        return None
    return Period(found, found, found.isoformat())
