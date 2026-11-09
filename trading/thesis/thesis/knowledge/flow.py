"""Flujo CocoIndex: intel.news -> embeddings -> knowledge.news (pgvector), incremental.

Solo se recalcula lo que cambió (memo): una noticia ya indexada no vuelve a pasar por el modelo, y una noticia
borrada del origen desaparece del índice. El estado incremental de CocoIndex vive en COCOINDEX_DB (archivo local).
Esquemas configurables (para los tests): KNOWLEDGE_SOURCE_SCHEMA (intel) y KNOWLEDGE_SCHEMA (knowledge).
"""
import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Annotated, AsyncIterator

import asyncpg
import cocoindex as coco
from cocoindex.connectors import postgres
from cocoindex.ops.sentence_transformers import SentenceTransformerEmbedder
from numpy.typing import NDArray

from .common import EMBED_MODEL, content_hash, news_text, pg_kwargs

PG = coco.ContextKey[asyncpg.Pool]("knowledge_pg")
EMBEDDER = coco.ContextKey[SentenceTransformerEmbedder]("knowledge_embedder", detect_change=True)
STATE_DIR = Path(os.getenv("THESIS_STATE_DIR", Path.home() / ".local" / "state" / "thesis"))


@dataclass
class NewsRow:
    id: str
    published_at: datetime | None
    source: str
    category: str
    title: str
    link: str
    summary: str


@dataclass
class NewsDoc:
    id: str
    published_at: datetime | None
    source: str
    category: str
    title: str
    link: str
    text: str
    content_hash: str
    embedding: Annotated[NDArray, EMBEDDER]


@coco.lifespan
async def _lifespan(builder: coco.EnvironmentBuilder) -> AsyncIterator[None]:
    async with asyncpg.create_pool(**pg_kwargs(os.getenv("TRADER_DB_DSN", "dbname=trader_ia")),
                                   min_size=1, max_size=4) as pool:
        builder.provide(PG, pool)
        builder.provide(EMBEDDER, SentenceTransformerEmbedder(EMBED_MODEL, device="cpu"))
        yield


@coco.fn(memo=True)
async def _process(row: NewsRow, table: postgres.TableTarget[NewsDoc]) -> None:
    text = news_text(row.title, row.summary)
    embedding = await coco.use_context(EMBEDDER).embed(text)   # normalizado (coseno = producto escalar)
    table.declare_row(row=NewsDoc(row.id, row.published_at, row.source, row.category, row.title, row.link,
                                  text, content_hash(text), embedding))


@coco.fn
async def _main() -> None:
    table = await postgres.mount_table_target(
        PG, table_name="news",
        table_schema=await postgres.TableSchema.from_class(NewsDoc, primary_key=["id"]),
        pg_schema_name=os.getenv("KNOWLEDGE_SCHEMA", "knowledge"))
    table.declare_vector_index(column="embedding", metric="cosine", method="hnsw")
    source = postgres.PgTableSource(coco.use_context(PG), table_name="news", row_type=NewsRow,
                                    pg_schema_name=os.getenv("KNOWLEDGE_SOURCE_SCHEMA", "intel"),
                                    columns=["id", "published_at", "source", "category", "title", "link", "summary"])
    await coco.mount_each(_process, source.fetch_rows().items(lambda r: r.id), table)


_APPS: dict[str, coco.App] = {}   # CocoIndex no admite registrar dos veces el mismo nombre en un proceso


def app(state_dir: Path | None = None) -> coco.App:
    state = state_dir or STATE_DIR
    state.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("COCOINDEX_DB", str(state / "cocoindex.db"))
    name = os.getenv("KNOWLEDGE_APP_NAME", "ThesisKnowledge")
    if name not in _APPS:
        _APPS[name] = coco.App(coco.AppConfig(name=name), _main)
    return _APPS[name]
