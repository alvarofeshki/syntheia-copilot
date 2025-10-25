from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import numpy as np
from openai import OpenAI
from sklearn.feature_extraction.text import TfidfVectorizer
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .models import Document, Embedding

settings = get_settings()


@dataclass
class Retrieval:
    source: str
    chunk_id: str
    text: str
    score: float


class RAGPipeline:
    def __init__(self) -> None:
        self._client = (
            OpenAI(api_key=settings.openai_api_key) if settings.openai_api_key else None
        )
        self._vectorizer: TfidfVectorizer | None = None
        self._tfidf_matrix = None
        self._tfidf_payload: list[Retrieval] = []

    def embed(self, text: str) -> list[float] | None:
        if not self._client:
            return None
        resp = self._client.embeddings.create(
            model=settings.embeddings_model, input=[text]
        )
        return resp.data[0].embedding

    def _vector_search(
        self, session: Session, question: str, k: int
    ) -> list[Retrieval]:
        query_vec = self.embed(question)
        if not query_vec:
            return []
        has_embeddings = (
            session.query(Embedding.id)
            .filter(Embedding.vector != None)
            .limit(1)
            .first()
        )  # noqa: E711
        if not has_embeddings:
            return []
        stmt = (
            select(Embedding, Document)
            .join(Document, Embedding.document_id == Document.id)
            .where(Embedding.vector != None)  # noqa: E711
            .order_by(Embedding.vector.cosine_distance(query_vec))
            .limit(k)
        )
        rows = session.execute(stmt).all()
        return [
            Retrieval(
                source=doc.source,
                chunk_id=emb.chunk_id,
                text=emb.text,
                score=self._cosine_similarity(query_vec, emb.vector),
            )
            for emb, doc in rows
        ]

    def _prepare_tfidf(self, session: Session) -> None:
        if self._tfidf_matrix is not None:
            return
        rows = session.execute(
            select(Embedding, Document).join(
                Document, Embedding.document_id == Document.id
            )
        ).all()
        if not rows:
            return
        texts = [emb.text for emb, _ in rows]
        self._vectorizer = TfidfVectorizer(stop_words="english")
        self._tfidf_matrix = self._vectorizer.fit_transform(texts)
        self._tfidf_payload = [
            Retrieval(
                source=doc.source, chunk_id=emb.chunk_id, text=emb.text, score=0.0
            )
            for emb, doc in rows
        ]

    def _tfidf_search(self, question: str, k: int) -> list[Retrieval]:
        if not self._vectorizer or self._tfidf_matrix is None:
            return []
        query_vec = self._vectorizer.transform([question])
        similarities = (self._tfidf_matrix @ query_vec.T).toarray().ravel()
        top_indices = np.argsort(similarities)[::-1][:k]
        return [
            Retrieval(
                source=self._tfidf_payload[idx].source,
                chunk_id=self._tfidf_payload[idx].chunk_id,
                text=self._tfidf_payload[idx].text,
                score=float(similarities[idx]),
            )
            for idx in top_indices
            if similarities[idx] > 0
        ]

    def retrieve(self, session: Session, question: str, k: int) -> list[Retrieval]:
        vector_hits = self._vector_search(session, question, k)
        if vector_hits:
            return vector_hits
        self._prepare_tfidf(session)
        return self._tfidf_search(question, k)

    @staticmethod
    def _cosine_similarity(a: Sequence[float], b: Sequence[float] | None) -> float:
        if b is None:
            return 0.0
        a_vec = np.array(a, dtype=float)
        b_vec = np.array(b, dtype=float)
        denom = (np.linalg.norm(a_vec) * np.linalg.norm(b_vec)) or 1.0
        return float(np.dot(a_vec, b_vec) / denom)


class LLMService:
    def __init__(self) -> None:
        self._client = (
            OpenAI(api_key=settings.openai_api_key) if settings.openai_api_key else None
        )

    def build_prompt(self, question: str, contexts: Sequence[Retrieval]) -> str:
        context_block = "\n\n".join(
            f"[#{idx+1} → {ctx.source}::{ctx.chunk_id}]\n{ctx.text}"
            for idx, ctx in enumerate(contexts)
        )
        prompt = (
            "You are Syntheia, a precise enterprise AI copilot. "
            "Answer with grounded facts using the provided context.\n"
            "If the context is insufficient, say so explicitly and do not fabricate.\n"
            "Citations are mandatory in the format [#n → file::chunk]."
        )
        prompt += f"\n\n<context>\n{context_block}\n</context>\n\nQuestion: {question}\nAnswer:"
        return prompt

    def chat(self, question: str, contexts: Sequence[Retrieval]) -> str:
        if not contexts:
            return "I don't have enough context to answer that right now."
        prompt = self.build_prompt(question, contexts)
        if self._client:
            completion = self._client.chat.completions.create(
                model=settings.chat_model,
                temperature=0.2,
                messages=[
                    {"role": "system", "content": "You are a safe, terse copilot."},
                    {"role": "user", "content": prompt},
                ],
            )
            return completion.choices[0].message.content or ""
        # Extractive fallback: stitch together best chunks.
        pieces = [ctx.text for ctx in contexts[:2]]
        return f"Based on records: {' '.join(pieces)}"
