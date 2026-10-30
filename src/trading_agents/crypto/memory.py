"""Memoria del sistema: diario de decisiones con su resultado y lecciones de la reflexión."""
import json
from datetime import datetime, timezone
from pathlib import Path


class Memory:
    def __init__(self, path: Path):
        self.path = path
        self.data = json.loads(path.read_text()) if path.exists() else {"cycles": 0, "journal": [], "lessons": []}

    def save(self) -> None:
        self.path.write_text(json.dumps(self.data, indent=2, ensure_ascii=False))

    @property
    def cycles(self) -> int:
        return self.data["cycles"]

    @property
    def lessons(self) -> list[str]:
        return self.data["lessons"]

    def record_decisions(self, decisions, prices: dict[str, float]) -> None:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        for d in decisions:
            if d.symbol in prices:
                self.data["journal"].append({"time": now, "symbol": d.symbol, "action": d.action,
                                             "confidence": d.confidence, "price": prices[d.symbol],
                                             "rationale": d.rationale})
        self.data["journal"] = self.data["journal"][-300:]
        self.data["cycles"] += 1
        self.save()

    def recent_with_outcomes(self, prices: dict[str, float], n: int = 30) -> list[dict]:
        """Cada decisión pasada con el movimiento de precio desde entonces (calculado en código)."""
        out = []
        for e in self.data["journal"][-n:]:
            now = prices.get(e["symbol"])
            move = None if now is None else round((now / e["price"] - 1) * 100, 2)
            out.append({"time": e["time"], "symbol": e["symbol"], "action": e["action"],
                        "confidence": e["confidence"], "price_move_since_pct": move,
                        "rationale": e["rationale"][:200]})
        return out

    def set_lessons(self, lessons: list[str]) -> None:
        self.data["lessons"] = lessons[:8]
        self.save()
