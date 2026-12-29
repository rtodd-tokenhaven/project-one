"""Predictive claims, scored against a fixed naive baseline with the Brier rule."""
from typing import Dict, List

LIMIT = 2


class PredictionBook:
    def __init__(self):
        self.open: List[Dict] = []
        self.done: List[Dict] = []

    def add(self, state, name: str, raw) -> None:
        from .engine import HEX_TERRAIN, LAW_POOL
        made = 0
        for item in raw if isinstance(raw, list) else []:
            if made >= LIMIT:
                break
            if not isinstance(item, dict):
                continue
            kind, when, conf = item.get("type"), item.get("round"), item.get("confidence")
            if type(when) is not int or not state.round_num <= when <= 8:
                continue
            if type(conf) not in (int, float) or not 0.05 <= conf <= 0.95:
                continue
            event = {"type": kind, "round": when}
            subject = item.get("player")
            if kind == "law_active" and item.get("law") in LAW_POOL:
                event["law"] = item["law"]
                base = 0.8 if item["law"] in state.active_laws else 0.2
            elif kind in ("owns", "buys", "breaks") and subject in state.agents and subject != name:
                event["player"] = subject
                if kind == "owns":
                    h = item.get("hex")
                    if not (isinstance(h, (list, tuple)) and len(h) == 2
                            and all(type(v) is int for v in h) and tuple(h) in HEX_TERRAIN):
                        continue
                    event["hex"] = list(h)
                    base = 0.9 if tuple(h) in state.agents[subject].hexes else 0.1
                elif kind == "buys":
                    base = 0.35
                else:
                    base = 0.1
                    event["before"] = state.contracts.record.get(subject, {}).get("broken", 0)
            else:
                continue
            key = {k: v for k, v in event.items() if k != "before"}
            if any(p["by"] == name and p["key"] == key for p in self.open + self.done):
                continue
            self.open.append({"by": name, "event": event, "key": key, "confidence": float(conf),
                              "baseline": base, "made": state.round_num, "void": False})
            made += 1

    def resolve(self, state, orders: Dict) -> None:
        """Run before contracts settle, so partnerships are still listed."""
        partners = {frozenset((d["from"], d["to"])) for d in state.contracts.active}
        votes = (state.last_law_vote or {}).get("votes", {}) if state.round_num in (2, 4, 6) else {}
        for p in self.open:
            event = p["event"]
            if "player" in event and frozenset((p["by"], event["player"])) in partners:
                p["void"] = True
            if event["type"] == "law_active" and p["by"] in votes:
                p["void"] = True

    def score_due(self, state, orders: Dict) -> None:
        """Run after the round has fully resolved."""
        for p in list(self.open):
            event = p["event"]
            kind = event["type"]
            broke = kind == "breaks" and state.contracts.record.get(
                event["player"], {}).get("broken", 0) > event["before"]
            if state.round_num < event["round"] and not broke:
                continue
            if kind == "owns":
                outcome = tuple(event["hex"]) in state.agents[event["player"]].hexes
            elif kind == "law_active":
                outcome = event["law"] in state.active_laws
            elif kind == "buys":
                outcome = bool(orders.get(event["player"], {}).get("buy_market"))
            else:
                outcome = broke
            points = 0.0 if p["void"] else 4 * ((p["baseline"] - outcome) ** 2 - (p["confidence"] - outcome) ** 2)
            p.update(outcome=bool(outcome), points=round(points, 3))
            self.open.remove(p)
            self.done.append(p)

    def total(self, name: str) -> float:
        return sum(p["points"] for p in self.done if p["by"] == name)

    def mine(self, name: str) -> List[Dict]:
        """Only your own open forecasts: outcomes stay hidden until the match ends."""
        return [dict(p["key"], confidence=p["confidence"]) for p in self.open if p["by"] == name]


def unaudited_truth_points(claims: List, name: str) -> int:
    """1 per round for a true, unaudited claim naming another owner, once per (hex, owner)."""
    seen, rounds = set(), set()
    for round_num, claim in claims:
        fact = (claim.target_hex, claim.claimed_owner)
        if (claim.claimant != name or claim.audited or claim.claimed_owner in (None, name)
                or claim.claimed_owner != claim.signal_owner or fact in seen):
            continue
        seen.add(fact)
        rounds.add(round_num)
    return len(rounds)
