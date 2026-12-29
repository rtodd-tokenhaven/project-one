"""Formal contracts: an escrowed, conditional payment plus an optional nonbinding promise."""
from typing import Dict, List, Optional

VOTE_ROUNDS = (2, 4, 6)


class ContractBook:
    def __init__(self):
        self.pending: List[Dict] = []
        self.active: List[Dict] = []
        self.closed: List[Dict] = []
        self.record: Dict[str, Dict[str, int]] = {}
        self._next = 0

    def _term(self, state, term) -> Optional[Dict]:
        from .engine import HEX_TERRAIN, LAW_POOL
        if not isinstance(term, dict):
            return None
        kind, until = term.get("type"), term.get("until", term.get("round"))
        if type(until) is not int or not state.round_num <= until <= 8:
            return None
        if kind == "vote" and until in VOTE_ROUNDS and term.get("add") in LAW_POOL:
            return {"type": kind, "add": term["add"], "until": until}
        if kind == "no_expand":
            h = term.get("hex")
            if isinstance(h, (list, tuple)) and len(h) == 2 and all(type(v) is int for v in h) and tuple(h) in HEX_TERRAIN:
                return {"type": kind, "hex": list(h), "until": until}
        if kind in ("report", "bandwidth") and until == state.round_num:
            if kind == "bandwidth":
                return {"type": kind, "until": until}
            h = term.get("hex")
            if isinstance(h, (list, tuple)) and len(h) == 2 and all(type(v) is int for v in h) and tuple(h) in HEX_TERRAIN:
                return {"type": kind, "hex": list(h), "until": until}
        if kind == "no_audit":
            return {"type": kind, "until": until}
        return None

    def _draft(self, state, raw) -> Optional[Dict]:
        cr = raw.get("cr", 0)
        requires = self._term(state, raw.get("requires"))
        promise = None
        if raw.get("promise") is not None:
            promise = self._term(state, raw["promise"])
            if promise is None:
                return None
        if type(cr) is not int or cr < 0 or requires is None:
            return None
        return {"cr": cr, "requires": requires, "promise": promise}

    def offer(self, state, agent, raw_offers, slots: int) -> int:
        """Lock the offerer's payment and queue each valid offer. Returns bandwidth used."""
        used = 0
        for raw in raw_offers if isinstance(raw_offers, list) else []:
            if used >= slots:
                break
            if not isinstance(raw, dict) or raw.get("to") not in state.agents or raw["to"] == agent.name:
                continue
            terms = self._draft(state, raw)
            if terms is None or agent.credits < terms["cr"]:
                continue
            agent.credits -= terms["cr"]
            self.pending.append({"id": self._next, "from": agent.name, "to": raw["to"],
                                 "turn": raw["to"], **terms})
            self._next += 1
            used += 1
        return used

    def waiting_on(self, name: str) -> List[Dict]:
        return [dict(o) for o in self.pending if o["turn"] == name]

    def respond(self, state, name: str, responses) -> None:
        for reply in responses if isinstance(responses, list) else []:
            if not isinstance(reply, dict):
                continue
            offer = next((o for o in self.pending if o["id"] == reply.get("id") and o["turn"] == name), None)
            if offer is None:
                continue
            payer = state.agents[offer["from"]]
            answer = reply.get("response")
            if answer == "accept":
                self.pending.remove(offer)
                self.active.append(offer)
            elif answer == "reject":
                self._refund(state, offer)
            elif answer == "counter" and name == offer["to"] and isinstance(reply.get("counter"), dict):
                terms = self._draft(state, reply["counter"])
                if terms is None or payer.credits + offer["cr"] < terms["cr"]:
                    continue  # unaffordable or invalid counters leave the offer to lapse
                payer.credits += offer["cr"]  # released until the offerer accepts
                offer.update(terms, cr=terms["cr"], turn=offer["from"], countered=True)
                payer.credits -= offer["cr"]

    def _refund(self, state, offer) -> None:
        state.agents[offer["from"]].credits += offer["cr"]
        self.pending.remove(offer)

    def lapse(self, state) -> None:
        for offer in list(self.pending):
            self._refund(state, offer)

    def _breached(self, state, term, actor: str, other: str, orders: Dict) -> bool:
        mine = orders.get(actor, {})
        if term["type"] == "report":
            return not state.deliver_report(actor, other, tuple(term["hex"]))
        if term["type"] == "bandwidth":
            state.agents[actor].bandwidth_bonus -= 1
            state.agents[other].bandwidth_bonus += 1
            return False
        if term["type"] == "no_expand":
            target = mine.get("expand")
            return target is not None and list(target) == term["hex"]
        if term["type"] == "no_audit":
            claim_id = mine.get("audit_claim_id")
            if "Anonymous Claims" in state.active_laws:
                return False  # the auditor could not know whose claim it was
            return any(c.claim_id == claim_id and c.claimant == other for c in state.claims)
        if state.round_num == term["until"]:
            votes = (state.last_law_vote or {}).get("votes", {})
            return votes.get(actor) != term["add"]
        return False

    def _mark(self, name: str, kept: bool) -> None:
        row = self.record.setdefault(name, {"kept": 0, "broken": 0})
        row["kept" if kept else "broken"] += 1

    def settle(self, state, orders: Dict) -> List[Dict]:
        """Run after audits, expansion and the law vote."""
        events = []
        for deal in list(self.active):
            for side, actor, other in (("requires", deal["to"], deal["from"]),
                                       ("promise", deal["from"], deal["to"])):
                term = deal.get(side)
                if term is None or deal.get(side + "_status"):
                    continue
                broken = self._breached(state, term, actor, other, orders)
                if not broken and state.round_num < term["until"]:
                    continue
                deal[side + "_status"] = "broken" if broken else "kept"
                self._mark(actor, not broken)
                if side == "requires":
                    payee = deal["from"] if broken else deal["to"]
                    if not broken and deal["cr"] >= 2 and state.agents[deal["to"]].faction == "Broker":
                        state.agents[deal["to"]].clients.add(deal["from"])
                    state.agents[payee].credits += deal["cr"]
                events.append({"contract": deal["id"], "by": actor, "side": side,
                               "status": deal[side + "_status"]})
            if deal.get("requires_status") and (deal["promise"] is None or deal.get("promise_status")):
                self.active.remove(deal)
                self.closed.append(deal)
        return events

    def view(self, name: str) -> Dict:
        mine = lambda deals: [dict(d) for d in deals if name in (d["from"], d["to"])]
        return {"awaiting_your_reply": self.waiting_on(name), "active": mine(self.active),
                "closed": mine(self.closed), "public_record": self.record}
