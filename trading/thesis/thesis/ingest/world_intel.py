"""Cliente MCP (stdio) de World Intel. El servidor corre en su propio entorno aislado (vendor/), fijado a un
commit revisado; solo recibe PATH y su carpeta de caché, ninguna clave ni variable del agente."""
import asyncio
import json
import os
from contextlib import AsyncExitStack
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[2]
SERVER = ROOT / "vendor" / "world-intel-mcp" / ".venv" / "bin" / "world-intel-mcp"
CACHE = Path(os.getenv("WORLD_INTEL_CACHE_DIR", Path.home() / ".cache" / "thesis-world-intel"))


class WorldIntelClient:
    def __init__(self, server: Path = SERVER, cache: Path = CACHE):
        if not server.exists():
            raise FileNotFoundError(f"No está instalado World Intel MCP en {server} (ver README, fase 1)")
        self._params = StdioServerParameters(command=str(server), args=[],
                                             env={"PATH": "/usr/bin:/bin", "XDG_CACHE_HOME": str(cache)})
        self._stack: AsyncExitStack | None = None
        self._session: ClientSession | None = None

    async def __aenter__(self) -> "WorldIntelClient":
        self._stack = AsyncExitStack()
        CACHE.mkdir(parents=True, exist_ok=True)   # el log del servidor va a su archivo, no a la salida del CLI
        errlog = self._stack.enter_context(open(CACHE / "server.log", "a"))
        read, write = await self._stack.enter_async_context(stdio_client(self._params, errlog=errlog))
        self._session = await self._stack.enter_async_context(ClientSession(read, write))
        await self._session.initialize()
        return self

    async def __aexit__(self, *exc) -> None:
        if self._stack:
            await self._stack.aclose()

    async def call(self, name: str, args: dict, timeout: float = 120) -> dict:
        res = await asyncio.wait_for(self._session.call_tool(name, args), timeout)
        if res.isError:
            raise RuntimeError(f"{name} devolvió un error")
        text = "".join(c.text for c in res.content if getattr(c, "type", "") == "text")
        return json.loads(text)
