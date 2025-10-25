from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
from typing import List

from openai import OpenAI

from apps.api.config import get_settings
from apps.api.db import get_session
from apps.api.models import Document, Embedding

try:
    from pypdf import PdfReader
except ImportError:  # pragma: no cover - optional dependency
    PdfReader = None

settings = get_settings()
client = OpenAI(api_key=settings.openai_api_key) if settings.openai_api_key else None


def chunk_text(text: str, size: int = 800, overlap: int = 80) -> List[str]:
    chunks: List[str] = []
    start = 0
    length = len(text)
    while start < length:
        end = min(length, start + size)
        chunks.append(text[start:end])
        start = max(0, end - overlap)
        if start >= length:
            break
    return [chunk.strip() for chunk in chunks if chunk.strip()]


def read_file(path: Path) -> str:
    if path.suffix.lower() == ".pdf":
        if not PdfReader:
            print(f"Skipping {path} (install pypdf for PDF support)")
            return ""
        reader = PdfReader(path)
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    return path.read_text(encoding="utf-8")


def compute_checksum(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def embed_text(chunks: List[str]) -> List[List[float] | None]:
    if not client or not chunks:
        return [None] * len(chunks)
    response = client.embeddings.create(model=settings.embeddings_model, input=chunks)
    return [record.embedding for record in response.data]


def main(data_dir: str, rebuild: bool = False) -> None:
    base = Path(data_dir)
    files = [*base.glob("**/*.md"), *base.glob("**/*.pdf")]
    files = [f for f in files if f.is_file()]
    if not files:
        print("No documents found in", base)
        return
    seeded = 0
    with get_session() as session:
        if rebuild:
            session.query(Embedding).delete()
            session.query(Document).delete()
            session.commit()
            print("Existing documents removed (rebuild mode)")
        for file in files:
            text = read_file(file)
            if not text.strip():
                continue
            checksum = compute_checksum(text)
            duplicate = (
                session.query(Document).filter(Document.checksum == checksum).first()
            )
            if duplicate and duplicate.path != str(file):
                print(f"Skipping {file} (duplicate of {duplicate.path})")
                continue
            document = session.query(Document).filter_by(path=str(file)).one_or_none()
            if document and document.checksum == checksum and not rebuild:
                print(f"No changes detected for {file}, skipping")
                continue
            if not document:
                document = Document(
                    source=file.name, path=str(file), version="v1", checksum=checksum
                )
                session.add(document)
                session.flush()
            else:
                document.checksum = checksum
            chunks = chunk_text(text)
            vectors = embed_text(chunks)
            session.query(Embedding).filter(
                Embedding.document_id == document.id
            ).delete()
            for idx, chunk in enumerate(chunks):
                vector = vectors[idx] if vectors else None
                embedding = Embedding(
                    document_id=document.id,
                    chunk_id=f"{document.id}:{idx}",
                    text=chunk,
                    vector=vector,
                    meta={"path": str(file)},
                )
                session.add(embedding)
            seeded += 1
        session.commit()
    print(f"Seeded {seeded} documents from {data_dir}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Seed documents into Postgres")
    parser.add_argument("--data-dir", default="data", help="Directory with source docs")
    parser.add_argument(
        "--rebuild", action="store_true", help="Purge and re-seed all documents"
    )
    args = parser.parse_args()
    main(args.data_dir, rebuild=args.rebuild)
