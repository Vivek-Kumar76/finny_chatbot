"""RAG over the files in knowledge/. Every '## heading' becomes one chunk.

Run build_index.py once to create embeddings. Without them, simple word matching is used.
"""
import hashlib
import json
import math
import re
from pathlib import Path

FOLDER = Path(__file__).parent.parent / "knowledge"
INDEX = FOLDER / "index.json"
STOP = set("a an the is are to of in on for and or i my me do does how what can should it ka ki ke ko hai hain kya kaise mein me par se kare karu karna karein karte hota hoti main".split())


def load_chunks():
    chunks = []
    for f in sorted(FOLDER.glob("*.md")):
        for part in re.split(r"^## ", f.read_text(encoding="utf-8"), flags=re.M)[1:]:
            title, _, body = part.partition("\n")
            chunks.append({"file": f.stem, "title": title.strip(), "text": body.strip()})
    return chunks


def fingerprint(chunks, model):
    return hashlib.sha256((model + json.dumps(chunks, ensure_ascii=False)).encode()).hexdigest()


def cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    return dot / ((math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))) or 1)


def mmr(query, items, k=3, weight=0.7):
    """Maximal Marginal Relevance: relevant to the question, but different from chunks already picked."""
    left, picked = list(items), []
    while left and len(picked) < k:
        best = max(left, key=lambda i: weight * cosine(i["vector"], query) - (1 - weight) * max((cosine(i["vector"], p["vector"]) for p in picked), default=0))
        left.remove(best)
        picked.append(best)
    return picked


def _words(text):
    return {w[:6] for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in STOP}


class Knowledge:
    def __init__(self, model):
        self.chunks, self.vectors = load_chunks(), None
        if INDEX.exists():
            saved = json.loads(INDEX.read_text())
            if saved["fingerprint"] == fingerprint(self.chunks, model):
                self.vectors = saved["vectors"]
            else:
                print("knowledge/index.json is out of date. Run build_index.py again.")

    def search(self, question, llm):
        if self.vectors:
            try:
                q = llm.embed([question], query=True)[0]
                items = [{**c, "vector": v} for c, v in zip(self.chunks, self.vectors)]
                near = sorted(items, key=lambda i: -cosine(i["vector"], q))[:8]
                return [{k: c[k] for k in ("file", "title", "text")} for c in mmr(q, near)]
            except Exception as e:
                print("Vector search failed, using word matching:", type(e).__name__)
        q = _words(question)
        scored = [(3 * len(q & _words(c["title"])) + len(q & _words(c["text"])), c) for c in self.chunks]
        return [c for s, c in sorted(scored, key=lambda x: -x[0]) if s >= 2][:3]
