"""Llamadas a Claude: salida estructurada y texto libre (con búsqueda web opcional)."""
import anthropic

FALLBACK_BETA = "server-side-fallback-2026-07-01"
WEB_SEARCH = {"type": "web_search_20260209", "name": "web_search", "max_uses": 5}

_client: anthropic.Anthropic | None = None


class AgentError(RuntimeError):
    pass


def client() -> anthropic.Anthropic:
    global _client
    _client = _client or anthropic.Anthropic()
    return _client


def ask_structured(model: str, system: str, user: str, schema: type, effort: str = "high"):
    response = client().beta.messages.parse(
        model=model,
        max_tokens=16000,
        betas=[FALLBACK_BETA],
        fallbacks="default",
        output_config={"effort": effort},
        system=system,
        messages=[{"role": "user", "content": user}],
        output_format=schema,
    )
    if response.stop_reason == "refusal":
        raise AgentError(f"El modelo rechazó la petición: {response.stop_details}")
    if response.parsed_output is None:
        raise AgentError(f"Respuesta sin datos estructurados (stop_reason={response.stop_reason})")
    return response.parsed_output


def ask_text(model: str, system: str, user: str, effort: str = "medium",
             web_search: bool = False, max_continuations: int = 4) -> str:
    messages = [{"role": "user", "content": user}]
    tools = [WEB_SEARCH] if web_search else []
    texts: list[str] = []
    for _ in range(max_continuations + 1):
        response = client().beta.messages.create(
            model=model,
            max_tokens=16000,
            betas=[FALLBACK_BETA],
            fallbacks="default",
            output_config={"effort": effort},
            system=system,
            messages=messages,
            tools=tools,
        )
        if response.stop_reason == "refusal":
            raise AgentError(f"El modelo rechazó la petición: {response.stop_details}")
        texts += [b.text for b in response.content if b.type == "text"]
        if response.stop_reason != "pause_turn":
            break
        # La búsqueda web se pausó en el servidor: se reenvía el turno y continúa sola
        messages.append({"role": "assistant", "content": response.content})
    return "\n".join(texts).strip()
