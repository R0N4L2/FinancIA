"""Piezas compartidas de la base de conocimiento: texto indexado, hash, plan de sincronización y conexiones."""
import hashlib
import re
import shlex

EMBED_MODEL = "BAAI/bge-small-en-v1.5"   # 384 dimensiones, CPU (DECISIONES de la fase 2)
DIMENSIONS = 384
MAX_TEXT = 1500
_IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")


def news_text(title: str, summary: str) -> str:
    """Texto que se indexa: título + resumen. El contenido es dato no fiable, nunca instrucciones."""
    text = f"{title}\n\n{summary}" if summary else title
    return text[:MAX_TEXT]


def content_hash(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()


def plan_sync(current: dict[str, str], indexed: dict[str, str]) -> tuple[list[str], list[str]]:
    """Qué hay que (re)indexar y qué borrar, comparando id -> hash del contenido."""
    upsert = [i for i, h in current.items() if indexed.get(i) != h]
    delete = [i for i in indexed if i not in current]
    return upsert, delete


def pg_kwargs(dsn: str) -> dict:
    """DSN de libpq ('dbname=x host=...') -> argumentos de asyncpg; por defecto, el socket local."""
    parts = dict(p.split("=", 1) for p in shlex.split(dsn) if "=" in p)
    out = {"database": parts.pop("dbname", "trader_ia"), "host": parts.pop("host", "/var/run/postgresql")}
    out.update({k: v for k, v in parts.items() if k in ("user", "port")})
    return out


def sqlalchemy_url(dsn: str, schema: str) -> str:
    """URL para txtai, con el search_path fijado al esquema (y public, donde vive el tipo vector).

    txtai no puede fijar el esquema por sí mismo con psycopg 3 (usa un parámetro en SET search_path)."""
    if not _IDENT.match(schema):
        raise ValueError(f"esquema no válido: {schema}")
    kw = pg_kwargs(dsn)
    user = f"{kw['user']}@" if "user" in kw else ""
    return (f"postgresql+psycopg://{user}/{kw['database']}?host={kw['host']}"
            f"&options=-csearch_path%3D{schema}%2Cpublic")
