"""Búsqueda híbrida con txtai sobre la base de conocimiento (todo en PostgreSQL).

- Vectores: pgvector (backend de txtai); palabras clave: búsqueda de texto de PostgreSQL (pgtext); contenido y
  filtros SQL en el mismo esquema (KNOWLEDGE_SEARCH_SCHEMA, por defecto knowledge_search).
- Los vectores de los documentos NO se recalculan: se reutilizan los que CocoIndex guardó en knowledge.news.
  El modelo solo se usa para las consultas.
- `sync` compara el hash del contenido y solo (re)indexa lo nuevo o cambiado y borra lo eliminado.
txtai guarda su configuración en una carpeta local (THESIS_STATE_DIR/knowledge-index); los datos, en PostgreSQL.
"""
import os
import re
from functools import lru_cache
from pathlib import Path

import numpy as np

from .common import DIMENSIONS, EMBED_MODEL, plan_sync, sqlalchemy_url

STATE_DIR = Path(os.getenv("THESIS_STATE_DIR", Path.home() / ".local" / "state" / "thesis"))
_PRECOMPUTED: dict[str, np.ndarray] = {}   # texto -> vector de CocoIndex (se rellena antes de indexar)
_IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")


@lru_cache(maxsize=1)
def _model():
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer(EMBED_MODEL, device="cpu")


# BGE recomienda esta instrucción solo en las consultas (no en los documentos) para recuperación
QUERY_INSTRUCTION = "Represent this sentence for searching relevant passages: "


def embed_texts(texts: list[str]) -> np.ndarray:
    """Transformación de txtai: vector precalculado si existe; si no (consultas), el modelo con su instrucción."""
    missing = [t for t in texts if t not in _PRECOMPUTED]
    vectors = _model().encode([QUERY_INSTRUCTION + t for t in missing], normalize_embeddings=True) if missing else []
    fresh = dict(zip(missing, vectors))
    return np.array([_PRECOMPUTED.get(t, fresh.get(t)) for t in texts], dtype=np.float32)


class KnowledgeIndex:
    def __init__(self, dsn: str, schema: str | None = None, state_dir: Path | None = None):
        self.schema = schema or os.getenv("KNOWLEDGE_SEARCH_SCHEMA", "knowledge_search")
        if not _IDENT.fullmatch(self.schema):
            raise ValueError(f"esquema no válido: {self.schema}")
        self.dsn = dsn
        self.path = (state_dir or STATE_DIR) / f"index-{self.schema}"
        url = sqlalchemy_url(dsn, self.schema)
        # La función se pasa directamente: no se activa ALLOW_RESOLVE_TRANSFORM (resolución por nombre de txtai)
        self.config = {"method": "external", "transform": embed_texts,
                       "dimensions": DIMENSIONS, "content": url,
                       "backend": "pgvector", "pgvector": {"url": url, "table": "vectors"},
                       "hybrid": True, "scoring": {"method": "pgtext", "url": url, "terms": True}}
        self._emb = None

    def _embeddings(self):
        if self._emb is None:
            from txtai import Embeddings
            self._emb = Embeddings()
            if (self.path / "config.json").exists() or (self.path / "config").exists():
                self._emb.load(str(self.path), config={**self.config, "transform": embed_texts})
            else:
                self._emb = Embeddings(self.config)
        return self._emb

    def _indexed(self) -> dict[str, str]:
        emb = self._embeddings()
        if not emb.count():
            return {}
        rows = emb.search("select id, content_hash from txtai", limit=10_000_000)
        return {r["id"]: r["content_hash"] for r in rows}

    def sync(self, conn, source_schema: str = "knowledge") -> dict:
        if not _IDENT.fullmatch(source_schema):
            raise ValueError(f"esquema no válido: {source_schema}")
        with conn.cursor() as cur:
            cur.execute(f"CREATE SCHEMA IF NOT EXISTS {self.schema}")
            cur.execute(f"SELECT id, content_hash FROM {source_schema}.news")
            current = dict(cur.fetchall())
        conn.commit()
        emb = self._embeddings()
        upsert_ids, delete_ids = plan_sync(current, self._indexed())
        if upsert_ids:
            with conn.cursor() as cur:
                cur.execute(f"SELECT id, text, title, link, source, category, published_at, content_hash, "
                            f"embedding::text FROM {source_schema}.news WHERE id = ANY(%s)", (upsert_ids,))
                rows = cur.fetchall()
            docs = []
            for i, text, title, link, source, category, published, h, vec in rows:
                _PRECOMPUTED[text] = np.array(vec.strip("[]").split(","), dtype=np.float32)
                docs.append({"id": i, "text": text, "title": title, "link": link, "source": source,
                             "category": category, "content_hash": h,
                             "published_at": published.isoformat() if published else None})
            (emb.upsert if emb.count() else emb.index)(docs)
        if delete_ids:
            emb.delete(delete_ids)
        if upsert_ids or delete_ids or not self.path.exists():
            self.path.mkdir(parents=True, exist_ok=True)
            emb.save(str(self.path))   # confirma en PostgreSQL y guarda la configuración local
        _PRECOMPUTED.clear()
        return {"indexed": len(upsert_ids), "deleted": len(delete_ids), "total": emb.count()}

    def search(self, query: str, k: int = 5, category: str | None = None, since: str | None = None) -> list[dict]:
        """Búsqueda híbrida con filtros opcionales. La consulta va como parámetro, nunca dentro del SQL."""
        sql = ("select id, title, link, source, category, published_at, text, score from txtai "
               "where similar(:q)")
        params = {"q": query}
        if category:
            sql += " and category = :category"
            params["category"] = category
        if since:
            sql += " and published_at >= :since"
            params["since"] = since
        return self._embeddings().search(sql, limit=k, parameters=params)

    def close(self) -> None:
        if self._emb is not None:
            self._emb.close()
            self._emb = None
