"""Shape of the data your backend sends."""
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, Field

from .dates import IST


def _to_ist_date(value):
    """MongoDB dates arrive as UTC, e.g. 2026-12-19T18:30:00Z, which is 20 December in India."""
    if isinstance(value, str) and "T" in value:
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if isinstance(value, datetime):
        return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).astimezone(IST).date()
    return value


Day = Annotated[date, BeforeValidator(_to_ist_date)]
Money = Annotated[Decimal, Field(ge=0, le=10**10, allow_inf_nan=False)]
Name = Annotated[str, Field(max_length=200)]


class Transaction(BaseModel):
    type: Literal["income", "expense", "transfer"]
    amount: Money
    category: Name = "Other"
    description: Name = ""
    date: Day


class Budget(BaseModel):
    category: Name
    limit: Money
    month: str | None = Field(None, pattern=r"^\d{4}-\d{2}$", description="2026-12. Empty means every month.")


class Goal(BaseModel):
    name: Name
    target: Money
    saved: Money = Decimal(0)
    target_date: Day | None = None


class Bill(BaseModel):
    name: Name
    amount: Money
    due_date: Day


class Account(BaseModel):
    name: Name
    balance: Annotated[Decimal, Field(ge=-(10**10), le=10**10, allow_inf_nan=False)]


class UserData(BaseModel):
    transactions: list[Transaction] = Field([], max_length=5000)
    budgets: list[Budget] = Field([], max_length=200)
    goals: list[Goal] = Field([], max_length=100)
    bills: list[Bill] = Field([], max_length=200)
    accounts: list[Account] = Field([], max_length=50)


class Profile(BaseModel):
    name: str = Field("", max_length=60)
    language: Literal["english", "hinglish", "hindi"] = "english"


class Context(BaseModel):
    """Returned with every reply. Send it back with the next message so follow-up questions work."""
    intent: str = Field("", max_length=30)
    category: str | None = Field(None, max_length=200)
    topic: str | None = Field(None, max_length=200)
    period: str | None = Field(None, max_length=60)


class InsightRequest(BaseModel):
    profile: Profile = Profile()
    data: UserData = UserData()


class ChatRequest(InsightRequest):
    message: str = Field(min_length=1, max_length=500)
    context: Context | None = None


class ChatReply(BaseModel):
    reply: str
    intent: str
    used_ai: bool = False
    action: dict | None = Field(None, description="Set when the user wants to add a transaction. Ask the user, then save it.")
    sources: list[str] = []
    context: Context = Context()
