import json
import math
import os
import re
from dataclasses import dataclass
from typing import Dict, List


@dataclass
class VectorDoc:
    text: str
    metadata: Dict[str, str]
    embedding: Dict[str, float]


class LocalVectorDB:
    def __init__(self, store_path: str) -> None:
        self.store_path = store_path
        self.docs: List[VectorDoc] = []
        self._load()

    def _load(self) -> None:
        if not os.path.exists(self.store_path):
            self.docs = []
            return
        with open(self.store_path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        self.docs = [
            VectorDoc(text=d["text"], metadata=d["metadata"], embedding=d["embedding"])
            for d in raw
        ]

    def _save(self) -> None:
        os.makedirs(os.path.dirname(self.store_path), exist_ok=True)
        with open(self.store_path, "w", encoding="utf-8") as f:
            json.dump(
                [{"text": d.text, "metadata": d.metadata, "embedding": d.embedding} for d in self.docs],
                f,
                ensure_ascii=False,
                indent=2,
            )

    @staticmethod
    def _tokenize(text: str) -> List[str]:
        return [t for t in re.split(r"[^\w\u4e00-\u9fff]+", text.lower()) if t]

    def embed(self, text: str) -> Dict[str, float]:
        tokens = self._tokenize(text)
        if not tokens:
            return {}
        freq: Dict[str, float] = {}
        for token in tokens:
            freq[token] = freq.get(token, 0.0) + 1.0
        norm = math.sqrt(sum(v * v for v in freq.values()))
        if norm == 0:
            return freq
        return {k: v / norm for k, v in freq.items()}

    @staticmethod
    def _cosine(a: Dict[str, float], b: Dict[str, float]) -> float:
        if not a or not b:
            return 0.0
        if len(a) > len(b):
            a, b = b, a
        return sum(v * b.get(k, 0.0) for k, v in a.items())

    def add_documents(self, chunks: List[str], metadatas: List[Dict[str, str]]) -> None:
        for text, meta in zip(chunks, metadatas):
            self.docs.append(VectorDoc(text=text, metadata=meta, embedding=self.embed(text)))
        self._save()

    def query(self, query_text: str, top_k: int = 5, required_metadata: Dict[str, str] = None) -> List[Dict[str, str]]:
        required_metadata = required_metadata or {}
        query_emb = self.embed(query_text)
        candidates: List[Dict[str, str]] = []
        for d in self.docs:
            if any(d.metadata.get(k) != v for k, v in required_metadata.items()):
                continue
            score = self._cosine(query_emb, d.embedding)
            candidates.append({"text": d.text, "metadata": d.metadata, "score": score})
        candidates.sort(key=lambda x: x["score"], reverse=True)
        return candidates[:top_k]


def chunk_text(text: str, chunk_size: int = 380, overlap: int = 60) -> List[str]:
    text = text.strip()
    if not text:
        return []
    chunks: List[str] = []
    start = 0
    while start < len(text):
        end = min(start + chunk_size, len(text))
        chunks.append(text[start:end])
        if end == len(text):
            break
        start = max(0, end - overlap)
    return chunks
