"""Creates knowledge/index.json. Run again after changing any file in knowledge/."""
import json

from dotenv import load_dotenv

load_dotenv()
from app.knowledge import INDEX, fingerprint, load_chunks  # noqa: E402
from app.llm import Gemini  # noqa: E402

llm, chunks = Gemini(), load_chunks()
vectors = []
for i in range(0, len(chunks), 20):
    vectors += llm.embed([f"{c['title']}\n{c['text']}" for c in chunks[i:i + 20]])
assert len(vectors) == len(chunks), "Expected one vector per chunk"
INDEX.write_text(json.dumps({"fingerprint": fingerprint(chunks, llm.embedding_model), "vectors": [[round(x, 6) for x in v] for v in vectors]}))
print(f"Saved {len(chunks)} chunks to {INDEX}")
