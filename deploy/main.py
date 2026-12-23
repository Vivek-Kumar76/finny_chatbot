from dotenv import load_dotenv
from fastapi import FastAPI

load_dotenv()  # reads GEMINI_API_KEY from .env

from app.analytics import insights
from app.bot import reply_to
from app.knowledge import Knowledge
from app.llm import Gemini
from app.models import ChatReply, ChatRequest, InsightRequest

app = FastAPI(title="Finny AI")
llm = Gemini()
knowledge = Knowledge(llm.embedding_model)


@app.get("/health")
def health():
    return {"status": "ok", "gemini_key_set": llm._client is not None, "vector_search": knowledge.vectors is not None}


@app.post("/chat", response_model=ChatReply)
def chat(req: ChatRequest):
    return reply_to(req, llm, knowledge)


@app.post("/insights")
def get_insights(req: InsightRequest):
    return {"insights": insights(req.data, req.profile)}