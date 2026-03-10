import fitz
import docx
import json
import numpy as np
from sentence_transformers import SentenceTransformer
import warnings
import os

warnings.filterwarnings("ignore")
os.environ["TOKENIZERS_PARALLELISM"] = "false"

# Load model lazily
_model = None
def get_model():
    global _model
    if _model is None:
        _model = SentenceTransformer("all-MiniLM-L6-v2")
    return _model

def extract_text(file_path: str, filename: str) -> str:
    text = ""
    try:
        if filename.lower().endswith(".pdf"):
            doc = fitz.open(file_path)
            for page in doc:
                text += page.get_text() + "\n"
        elif filename.lower().endswith(".docx"):
            doc = docx.Document(file_path)
            for para in doc.paragraphs:
                text += para.text + "\n"
        elif filename.lower().endswith(".txt"):
            with open(file_path, "r", encoding="utf-8") as f:
                text = f.read()
    except Exception as e:
        print(f"Error extracting text from {filename}: {e}")
    return text

def chunk_text(text: str, chunk_size: int = 500, overlap: int = 50) -> list[str]:
    words = text.split()
    chunks = []
    i = 0
    while i < len(words):
        chunk = " ".join(words[i:i + chunk_size])
        if chunk.strip():
            chunks.append(chunk)
        i += chunk_size - overlap
    return chunks

def get_embedding(text: str) -> list[float]:
    model = get_model()
    return model.encode(text).tolist()

def get_embeddings_batch(texts: list[str]) -> list[list[float]]:
    model = get_model()
    return [emb.tolist() for emb in model.encode(texts)]

def cosine_similarity(a: list[float], b: list[float]) -> float:
    a_np = np.array(a)
    b_np = np.array(b)
    norm_a = np.linalg.norm(a_np)
    norm_b = np.linalg.norm(b_np)
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return float(np.dot(a_np, b_np) / (norm_a * norm_b))

def retrieve_relevant_chunks(query: str, db_chunks: list, top_k: int = 3) -> list[str]:
    if not db_chunks:
        return []
    
    query_emb = get_embedding(query)
    scored_chunks = []
    for chunk in db_chunks:
        try:
            chunk_emb = json.loads(chunk.embedding_json)
            score = cosine_similarity(query_emb, chunk_emb)
            scored_chunks.append((score, chunk.content))
        except Exception:
            pass
        
    scored_chunks.sort(key=lambda x: x[0], reverse=True)
    # Filter with a basic threshold to return only relevant context
    return [c[1] for c in scored_chunks[:top_k] if c[0] > 0.25]
