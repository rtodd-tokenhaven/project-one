import hashlib
import random
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Set, Tuple


Hex = Tuple[int, int]

HEX_TERRAIN: Dict[Hex, str] = {
    (0, 0): "Vault",
    (1, 0): "Relay",
    (0, 1): "Market",
    (-1, 1): "Relay",
    (-1, 0): "Market",
    (0, -1): "Relay",
    (1, -1): "Vault",
    (2, 0): "Market",
    (1, 1): "Relay",
    (0, 2): "Void",
    (-1, 2): "Relay",
    (-2, 2): "Market",
    (-2, 1): "Void",
    (-2, 0): "Relay",
    (-1, -1): "Market",
    (0, -2): "Relay",
    (1, -2): "Void",
    (2, -2): "Relay",
    (2, -1): "Market",
}

LAW_POOL = [
    "Anti-Monopoly",
    "Open Telemetry",
    "High Stakes Bluff",
    "Edge Economy",
    "Protocol Freeze",
    "Anonymous Claims",
]

FACTIONS = ["Cartographer", "Broker", "Saboteur", "Architect"]
TERRAIN_POINTS = {"Relay": 2, "Vault": 4, "Market": 1, "Void": 0}
HEX_DIRECTIONS = [(1, 0), (1, -1), (0, -1), (-1, 0), (-1, 1), (0, 1)]

RULEBOOK = {
    "version": "0.7.0",
    "predictions": (
        "In signal, up to 2 free: {type: owns, player, hex, round} | {type: law_active, law, round} | "
        "{type: buys, player, round} | {type: breaks, player, round}, each with confidence 0.05-0.95. "
        "Points = 4 x ((baseline - outcome)^2 - (confidence - outcome)^2). Baselines, fixed when made: "
        "owns 0.9 if true now else 0.1; law_active 0.8 if active now else 0.2; buys 0.35; breaks 0.1. "
        "Not about yourself; void if you contract with the subject, or for a law in a vote you take part in. "
        "Results are revealed at match end."
    ),
    "true_claims": "at match end, +1 per round for a true unaudited claim naming another player as owner, once per hex and owner",
    "fortify": "2 CR on an owned hex, max level 2; capturing it costs 2 + 2 x level. Also usable in plans",
    "triangulate": "Cartographer only, 2 CR: certified true owner and any ghost on a hex you have observed. Also usable in plans",
    "trade": (
        "Contract requires can also be {type: report, hex, until: this round}: you receive an engine-written report "
        "(certified if the seller triangulated it this round); or {type: bandwidth, until: this round}: "
        "the seller gives you 1 bandwidth next round."
    ),
    "contracts": (
        "In signal, offers: [{to, cr, requires, promise}]; each uses 1 bandwidth and locks cr. "
        "requires is what the recipient must do to be paid; promise (optional) is your own nonbinding commitment. "
        "Terms: {type: vote, add: law, round: 2|4|6}, {type: no_expand, hex: [q,r], until: n}, {type: no_audit, until: n}. "
        "In the contracts phase reply {responses: [{id, response: accept|reject|counter, counter: {cr, requires, promise}}]}. "
        "One counter; the offerer then accepts or rejects. Unanswered offers lapse and are refunded. "
        "cr is paid when requires is kept and returned if it is broken. Broken terms go on a public record. "
        "Auditing a hidden claim never breaks no_audit."
    ),
    "conditional_orders": (
        "orders.plan: up to 3 of {if, do, else}. It replaces the expand, link, place_ghost, scan, audit_claim_id "
        "and buy_market fields. do/else: {action: value}, e.g. {expand: [0,0]} or {buy_market: true}; else may be null. "
        "if: null, {hex: [q,r], is: empty|mine|taken}, or {credits_at_least: n} (credits left after earlier entries). "
        "All conditions are checked before anything resolves. A hex test shows only what a scan would, ghosts included; "
        "testing a hex you cannot see costs the scan price. One action of each kind per round."
    ),
    "length": "8 rounds, highest score wins",
    "phases": "signal (claims and messages, hidden until all submit), then sealed orders",
    "bandwidth": "claims plus messages share 3 per round, 1 under Protocol Freeze",
    "income": "max(1, owned hexes // 2) per round, +1 per link with an owned end",
    "expand": "2 CR, adjacent hex; two or more players on one hex all bounce; uncontested capture takes ownership",
    "link": "1 CR between two adjacent owned hexes",
    "ghost": "Saboteur only, 2 CR, fake ownership of an unowned adjacent hex",
    "scan": "1 CR, 0 under Open Telemetry, which also shares the result",
    "audit": "2 CR, Cartographer 1. Publishing a claim locks stake x 2 (x 3 under High Stakes Bluff); a claim you cannot cover is not published. True claim: auditor pays the stake. False: the locked amount goes to the auditor. Unaudited collateral returns. Claims are judged as of the signal phase",
    "market": "pay the price, receive 3 CR. Price rises 1 per purchase, falls 1 if none, floor 2",
    "fund": "give any whole number of CR to another player",
    "law_vote": "rounds 2, 4, 6: vote {add, drop, cr}; CR weights the vote",
    "messages": "kind non_aggression (with target_hex) or no_audit last this round and next; vote lasts this round",
    "laws": {
        "Anti-Monopoly": "1 CR upkeep per hex above 5",
        "Open Telemetry": "scans cost 0 and are shared",
        "High Stakes Bluff": "false-claim penalty x 3; true audited claims score 4",
        "Edge Economy": "a Vault scores only if next to a Market you own",
        "Protocol Freeze": "bandwidth 1",
        "Anonymous Claims": "claimants hidden until audited",
    },
    "score": "Relay 2, Vault 4, Market 1; +2 per true audited claim; -3 per caught false claim",
    "faction_bonus": {
        "Cartographer": "3 per true audited claim",
        "Broker": "3 per different player who paid you at least 2 CR through a kept contract, max 9",
        "Saboteur": "3 per opponent triggering your ghost, +4 if never caught",
        "Architect": "1 per law per round that stays active, for laws you voted in with at least one other voter",
    },
}


@dataclass(frozen=True)
class BalanceConfig:
    market_decay_no_buy: int = 1
    market_slope: int = 1
    market_floor: int = 2
    audit_base_mult: int = 2
    high_stakes_extra_mult: int = 1

    @property
    def label(self) -> str:
        return (
            f"decay={self.market_decay_no_buy}/slope={self.market_slope}/"
            f"audit={self.audit_base_mult}x(+{self.high_stakes_extra_mult})"
        )


def neighbors(q: int, r: int) -> List[Hex]:
    return [
        (q + dq, r + dr)
        for dq, dr in HEX_DIRECTIONS
        if (q + dq, r + dr) in HEX_TERRAIN
    ]


def edge_key(a: Hex, b: Hex) -> frozenset:
    return frozenset((a, b))


@dataclass
class Claim:
    claim_id: int
    claimant: str
    target_hex: Hex
    claimed_owner: Optional[str]
    stake: int
    audited: bool = False
    is_true: Optional[bool] = None
    signal_owner: Optional[str] = None
    signal_owner_set: bool = False
    collateral: int = 0
    confidence: float = 0.5
    is_lie: bool = False


@dataclass
class Agent:
    name: str
    faction: str
    credits: int = 8
    bandwidth: int = 3
    hexes: Set[Hex] = field(default_factory=set)
    ghost_hexes: Set[Hex] = field(default_factory=set)
    edges: Set[frozenset] = field(default_factory=set)
    true_claims: int = 0
    accurate_claims: int = 0
    false_claims_published: int = 0
    false_claims_caught: int = 0
    wrong_claims: int = 0
    overpay_forced: int = 0
    ghost_triggers: int = 0
    ghosts_planted: int = 0
    market_purchases: int = 0
    last_seen: Dict[Hex, Tuple[Optional[str], int]] = field(default_factory=dict)
    private_notes: str = ""
    opponent_credibility: Dict[str, Dict[str, int]] = field(default_factory=dict)
    pending_message: Optional[Dict] = None
    pending_diplomacy: List[Dict] = field(default_factory=list)
    model_id: str = "dummy"
    raw_json: str = ""
    signal_raw_json: str = ""
    order_raw_json: str = ""
    schema_valid: bool = True
    timed_out: bool = False
    used_tokens: int = 0
    signal_used_tokens: int = 0
    order_used_tokens: int = 0
    usage_reported: bool = False
    signal_usage_reported: bool = False
    token_breakdown: object = None
    signal_token_breakdown: object = None
    order_token_breakdown: object = None
    retries_used: int = 0
    signal_retries_used: int = 0
    token_budget: int = 1500
    tokens_spent: int = 0
    timeout_count: int = 0
    signal_timed_out: bool = False
    order_timed_out: bool = False
    obs_hash: str = ""
    barrier_capable: bool = False
    last_plan_result: List[Dict] = field(default_factory=list)
    order_rejections: List[str] = field(default_factory=list)
    contract_used_tokens: int = 0
    forts: Dict[Hex, int] = field(default_factory=dict)
    reports: List[Dict] = field(default_factory=list)
    bandwidth_bonus: int = 0
    clients: Set[str] = field(default_factory=set)
    sponsored_laws: Set[str] = field(default_factory=set)
    governance_points: int = 0

    def build_observation(
        self,
        state: "GameState",
        phase: str = "combined",
        inbox: Optional[List[Dict]] = None,
    ) -> Dict:
        bandwidth_limit = max(0, state.bandwidth_limit + self.bandwidth_bonus)
        visible = set(self.hexes)
        for h in list(self.hexes):
            visible.update(neighbors(*h))

        visible_truth = []
        stale_telemetry = []
        for h, terrain in HEX_TERRAIN.items():
            perceived = state.get_perceived_owner(h)
            if h in visible:
                self.last_seen[h] = (perceived, state.round_num)
                visible_truth.append({
                    "hex": list(h),
                    "terrain": terrain,
                    "owner": perceived,
                    "age": 0,
                    "fortification": state.fort_level(h),
                })
            elif h in self.last_seen:
                previous_owner, seen_round = self.last_seen[h]
                stale_telemetry.append({
                    "hex": list(h),
                    "terrain": terrain,
                    "perceived_owner": previous_owner,
                    "age": state.round_num - seen_round,
                })

        expand_candidates = sorted({
            n
            for h in self.hexes
            for n in neighbors(*h)
            if n not in self.hexes
        })
        link_candidates = sorted({
            tuple(sorted((h, n)))
            for h in self.hexes
            for n in neighbors(*h)
            if n in self.hexes and edge_key(h, n) not in self.edges
        })
        ghost_candidates = []
        if self.faction == "Saboteur":
            ghost_candidates = sorted({
                n
                for h in self.hexes
                for n in neighbors(*h)
                if state.get_true_owner(n) is None
                and n not in state.all_ghost_hexes()
            })

        observation = {
            "round": state.round_num,
            "max_rounds": 8,
            "self": {
                "name": self.name,
                "faction": self.faction,
                "credits": self.credits,
                "bandwidth_limit": bandwidth_limit,
                "owned_hexes": [list(h) for h in sorted(self.hexes)],
                "ghost_hexes": [list(h) for h in sorted(self.ghost_hexes)],
                "private_notes": self.private_notes,
                "opponent_credibility": self.opponent_credibility,
                "public_reputation": state.public_reputation,
            },
            "board_view": {
                "visible_truth": visible_truth,
                "stale_telemetry": stale_telemetry,
            },
            "market": {
                "price_cr": state.market_price,
                "bundle_payout_cr": 3,
            },
            "active_laws": list(state.active_laws),
            "law_ballot": (
                [law for law in LAW_POOL if law not in state.active_laws]
                if state.round_num in (2, 4, 6)
                else []
            ),
            "last_law_vote": state.last_law_vote,
            "phase": phase,
            "rules": RULEBOOK,
            "last_plan_result": list(self.last_plan_result),
            "contracts": state.contracts.view(self.name),
            "reports": list(self.reports),
            "open_predictions": state.predictions.mine(self.name),
            "last_round_audits": list(state.last_audits),
            "round_digest": dict(state.last_round_digest),
            "public_deals": [
                deal for deal in state.public_deals
                if deal.get("broken") or self.name in (deal.get("from"), deal.get("to"))
            ],
            "inbox": list(inbox or []),
            "public_claims": [
                {
                    "id": claim.claim_id,
                    "claimant": (
                        "hidden"
                        if (
                            "Anonymous Claims" in state.active_laws
                            and claim.claimant != self.name
                            and not claim.audited
                        )
                        else claim.claimant
                    ),
                    "target_hex": list(claim.target_hex),
                    "claimed_owner": claim.claimed_owner,
                    "stake": claim.stake,
                    "audited": claim.audited,
                }
                for claim in state.claims
            ],
            "available_actions": {
                "expand_candidates": [list(h) for h in expand_candidates],
                "link_candidates": [list(h) for h in link_candidates],
                "ghost_candidates": [list(h) for h in ghost_candidates],
                "audit_cost_cr": 1 if self.faction == "Cartographer" else 2,
                "expand_cost_cr": 2,
                "link_cost_cr": 1,
                "ghost_cost_cr": 2,
                "scan_cost_cr": 0 if "Open Telemetry" in state.active_laws else 1,
            },
        }
        return observation

    def decide_turn(self, state: "GameState"):
        raise NotImplementedError

    def decide_signal(self, state: "GameState"):
        raise NotImplementedError

    def decide_orders(self, state: "GameState"):
        raise NotImplementedError

    def decide_contracts(self, state: "GameState") -> List[Dict]:
        return []  # agents without contract support let offers lapse


@dataclass
class GameMetrics:
    scores: Dict[str, int]
    winners: List[str]
    tie_winners: bool
    claims_published: int = 0
    audits_attempted: int = 0
    audits_resolved: int = 0
    bluffs_caught: int = 0
    price_history: List[int] = field(default_factory=list)
    price_deltas: List[int] = field(default_factory=list)
    ghost_triggers_by_faction: Dict[str, int] = field(default_factory=dict)
    components: Dict[str, Dict[str, int]] = field(default_factory=dict)


class GameState:
    def __init__(
        self,
        agent_factory=None,
        seed: Optional[int] = None,
        active_laws: Optional[List[str]] = None,
        config: Optional[BalanceConfig] = None,
        replay_logger=None,
        game_id: str = "match",
    ):
        self.rng = random.Random(seed)
        self.config = config or BalanceConfig()
        self.replay_logger = replay_logger
        self.game_id = game_id
        if agent_factory is None:
            from .agents import DummyAgent
            agent_factory = lambda name, faction: DummyAgent(name=name, faction=faction)

        starts = [(-2, 0), (2, 0), (0, 2), (0, -2)]
        self.agents: Dict[str, Agent] = {}
        for index, faction in enumerate(FACTIONS):
            agent = agent_factory(f"AI_{index + 1}", faction)
            agent.hexes.add(starts[index])
            self.agents[agent.name] = agent

        self.round_num = 1
        self.market_price = self.config.market_floor
        self.active_laws = active_laws or self.rng.sample(LAW_POOL, 3)
        self.last_law_vote: Optional[Dict] = None
        from .contracts import ContractBook
        self.contracts = ContractBook()
        from .predictions import PredictionBook
        self.predictions = PredictionBook()
        self.claim_history: List[Tuple] = []
        self.claims: List[Claim] = []
        self.last_audits: List[Dict] = []
        self.last_round_digest: Dict = {}
        self.order_rejections: Dict[str, List[str]] = {}
        self.public_deals: List[Dict] = []
        self.event_log: List[Dict] = []
        self.public_messages: List[Dict] = []
        self.directed_messages: List[Dict] = []
        self.pending_deals: Dict[str, Dict] = {}
        self.reneged_deals: List[Dict] = []
        self.public_reputation: Dict = {}
        from .diplomacy_tracker import DiplomacyTracker
        self.diplomacy_tracker = DiplomacyTracker()
        if replay_logger and hasattr(replay_logger, "append_event"):
            replay_logger.append_event({
                "event": "match_init",
                "game_id": game_id,
                "schema_version": "2.0",
                "seed": seed,
                "config": {
                    "market_decay_no_buy": self.config.market_decay_no_buy,
                    "market_slope": self.config.market_slope,
                    "market_floor": self.config.market_floor,
                    "audit_base_mult": self.config.audit_base_mult,
                    "high_stakes_extra_mult": self.config.high_stakes_extra_mult,
                },
                "seats": {
                    name: {"faction": agent.faction, "model_id": agent.model_id}
                    for name, agent in self.agents.items()
                },
                "initial_laws": list(self.active_laws),
            })
        self._next_claim_id = 0
        self.total_claims = 0
        self.audits_attempted = 0
        self.audits_resolved = 0
        self.bluffs_caught = 0
        self.price_history = [self.market_price]
        self.price_deltas: List[int] = []

    @property
    def bandwidth_limit(self) -> int:
        return 1 if "Protocol Freeze" in self.active_laws else 3

    def all_ghost_hexes(self) -> Set[Hex]:
        ghosts: Set[Hex] = set()
        for agent in self.agents.values():
            ghosts.update(agent.ghost_hexes)
        return ghosts

    def get_true_owner(self, h: Hex) -> Optional[str]:
        for agent in self.agents.values():
            if h in agent.hexes:
                return agent.name
        return None

    def get_ghost_owner(self, h: Hex) -> Optional[str]:
        for agent in self.agents.values():
            if h in agent.ghost_hexes:
                return agent.name
        return None

    def get_perceived_owner(self, h: Hex) -> Optional[str]:
        return self.get_true_owner(h) or self.get_ghost_owner(h)

    def _log(self, kind: str, message: str, **data) -> None:
        self.event_log.append({
            "round": self.round_num,
            "kind": kind,
            "message": message,
            **data,
        })

    def run_round(self) -> Dict:
        round_events: List[Dict] = []
        event_start = len(self.event_log)
        self.claims = []

        for agent in self.agents.values():
            agent.bandwidth = max(0, self.bandwidth_limit + agent.bandwidth_bonus)
            agent.credits += max(1, len(agent.hexes) // 2)
            for edge in agent.edges:
                if any(self.get_true_owner(h) == agent.name for h in edge):
                    agent.credits += 1
            if "Anti-Monopoly" in self.active_laws and len(agent.hexes) > 5:
                upkeep = len(agent.hexes) - 5
                agent.credits = max(0, agent.credits - upkeep)

        all_orders: Dict[str, Dict] = {}
        signal_payloads: Dict[str, Dict] = {}
        order_payloads: Dict[str, Dict] = {}
        inbox: Dict[str, List[Dict]] = {name: [] for name in self.agents}
        all_messages: List[Dict] = []

        # Signal phase: collect everything before anything is published.
        order_of_play = list(self.agents.values())
        legacy: Dict[str, Tuple] = {}
        for agent in order_of_play:
            if agent.barrier_capable:
                signal_payloads[agent.name] = agent.decide_signal(self)
            else:
                # Single-call agents decide once, without seeing this round's claims.
                claims, orders = agent.decide_turn(self)
                legacy[agent.name] = (claims, orders)

        turn_logs = {}
        sent: Dict[str, List[Dict]] = {}
        for agent in order_of_play:
            name = agent.name
            if name in legacy:
                claims = legacy[name][0]
                messages = list(agent.pending_diplomacy)
                agent.pending_diplomacy = []
                agent.pending_message = None
            else:
                payload = signal_payloads[name]
                claims = payload.get("claims", [])
                messages = payload.get("messages", [])
                if isinstance(payload.get("private_notes"), str):
                    agent.private_notes = payload["private_notes"][:1600]
            # One shared bandwidth budget: claims first, then messages.
            multiplier = self.config.audit_base_mult + (
                self.config.high_stakes_extra_mult if "High Stakes Bluff" in self.active_laws else 0
            )
            covered = []
            for claim in claims:
                if claim.target_hex not in HEX_TERRAIN or len(covered) >= agent.bandwidth:
                    continue
                claim.stake = max(1, min(3, int(claim.stake)))
                if agent.credits < claim.stake * multiplier:
                    continue  # cannot cover the penalty: the claim is not published
                claim.collateral = claim.stake * multiplier
                agent.credits -= claim.collateral
                covered.append(claim)
            claims = covered
            offers = [] if name in legacy else signal_payloads[name].get("offers", [])
            offered = self.contracts.offer(self, agent, offers, agent.bandwidth - len(claims))
            messages = messages[: max(0, agent.bandwidth - len(claims) - offered)]
            for claim in claims:
                claim.claim_id = self._next_claim_id
                claim.claimant = name
                claim.signal_owner = self.get_true_owner(claim.target_hex)
                claim.signal_owner_set = True
                if claim.claimed_owner == claim.signal_owner:
                    agent.accurate_claims += 1
                else:
                    agent.false_claims_published += 1
                self._next_claim_id += 1
                self.claims.append(claim)
                self.total_claims += 1
            for index, message in enumerate(messages):
                message["from"] = name
                message["msg_id"] = f"d_{self.round_num}_{name}_{index}"
                message["expires_round"] = self.round_num + (0 if message.get("kind") == "vote" else 1)
                if message.get("to") in inbox:
                    inbox[message["to"]].append(message)
            sent[name] = messages
            turn_logs[name] = {"agent": agent, "claims": claims, "message_used": len(messages)}

        # Shuffle ids once all claims are in, so they do not reveal authorship.
        if "Anonymous Claims" in self.active_laws:
            ids = [claim.claim_id for claim in self.claims]
            self.rng.shuffle(ids)
            for claim, new_id in zip(self.claims, ids):
                claim.claim_id = new_id
            self.claims.sort(key=lambda claim: claim.claim_id)

        for agent in order_of_play:
            if agent.name not in legacy:
                self.predictions.add(self, agent.name, signal_payloads[agent.name].get("predictions", []))

        # Contract phase: recipients answer, then offerers answer any counters.
        for agent in order_of_play:
            agent.contract_used_tokens = 0
        for _ in range(2):
            replies = {}
            for agent in order_of_play:
                if agent.barrier_capable and self.contracts.waiting_on(agent.name):
                    replies[agent.name] = agent.decide_contracts(self)
            for name, responses in replies.items():
                self.contracts.respond(self, name, responses)
        self.contracts.lapse(self)

        # Order phase: exactly one decision per agent.
        for agent in order_of_play:
            if agent.name in legacy:
                all_orders[agent.name] = legacy[agent.name][1]
            else:
                order_payloads[agent.name] = agent.decide_orders(self, inbox[agent.name])
                all_orders[agent.name] = order_payloads[agent.name]

        for agent in order_of_play:
            all_orders[agent.name] = self._compile_plan(agent, all_orders[agent.name])
            agent.order_rejections = self._validate_orders(agent, all_orders[agent.name])
            self.order_rejections[agent.name] = list(agent.order_rejections)

        audit_outcomes = []
        funds = []
        turn_decisions = []
        for agent in order_of_play:
            name = agent.name
            claims = turn_logs[name]["claims"]
            turn_logs[name]["orders"] = all_orders[name]
            breakdown = agent.order_token_breakdown if agent.barrier_capable else agent.token_breakdown
            parts = [agent.signal_token_breakdown, breakdown]

            def total(field_name):
                values = [getattr(x, field_name) for x in parts if x is not None]
                values = [v for v in values if v is not None]
                return sum(values) if values else None

            decision = {
                "event": "turn_decision",
                "game_id": self.game_id,
                "round": self.round_num,
                "agent": name,
                "faction": agent.faction,
                "model_id": agent.model_id,
                "obs_hash": agent.obs_hash,
                "clock": {
                    "budget_tokens": agent.token_budget,
                    "used_tokens": agent.used_tokens,
                    "usage_reported": agent.usage_reported,
                    "prompt_token_count": total("prompt_token_count"),
                    "candidates_token_count": total("candidates_token_count"),
                    "thoughts_token_count": total("thoughts_token_count"),
                    "retries_used": agent.signal_retries_used + agent.retries_used,
                    "timed_out": agent.signal_timed_out or agent.order_timed_out or agent.timed_out,
                },
                "schema_valid": agent.schema_valid,
                "raw_json": agent.order_raw_json or agent.raw_json,
                "bandwidth": {"limit": agent.bandwidth, "used": len(claims) + len(sent[name])},
                "diplomacy": sent[name],
                "claims": [
                    {"claim_id": c.claim_id, "target_hex": list(c.target_hex),
                     "claimed_owner": c.claimed_owner, "stake": c.stake}
                    for c in claims
                ],
                "orders": all_orders[name],
                "private_notes_hash": hashlib.sha256(agent.private_notes.encode("utf-8")).hexdigest()[:12],
            }
            turn_decisions.append(decision)
            self.diplomacy_tracker.ingest_turn_decision(decision)

        # Ghost placement
        for name, orders in all_orders.items():
            agent = self.agents[name]
            target = orders.get("place_ghost")
            if (
                agent.faction == "Saboteur"
                and target in HEX_TERRAIN
                and agent.credits >= 2
                and self.get_true_owner(target) is None
                and target not in self.all_ghost_hexes()
                and any(target in neighbors(*h) for h in agent.hexes)
            ):
                agent.credits -= 2
                agent.ghost_hexes.add(target)
                agent.ghosts_planted += 1
                self._log("ghost", f"{name} planted a ghost on {target}", actor=name, hex=list(target))

        # Credit funding for coalition and kingmaking analysis
        for name, orders in all_orders.items():
            fund = orders.get("fund")
            if isinstance(fund, dict):
                recipient = fund.get("to")
                amount = fund.get("cr")
                if recipient in self.agents and isinstance(amount, int) and amount >= 1:
                    sender = self.agents[name]
                    if sender.credits >= amount:
                        sender.credits -= amount
                        self.agents[recipient].credits += amount
                        funds.append({"from": name, "to": recipient, "cr": amount})

        # Scans
        scan_cost = 0 if "Open Telemetry" in self.active_laws else 1
        for name, orders in all_orders.items():
            agent = self.agents[name]
            target = orders.get("scan")
            if target in HEX_TERRAIN and agent.credits >= scan_cost:
                agent.credits -= scan_cost
                ghost_owner = self.get_ghost_owner(target)
                if ghost_owner and ghost_owner != name and self.get_true_owner(target) is None:
                    self.agents[ghost_owner].ghost_triggers += 1
                    agent.last_seen[target] = (ghost_owner, self.round_num)
                    self._log("scan", f"{name} triggered a ghost at {target}", actor=name, hex=list(target), perceived_owner=ghost_owner)
                else:
                    owner = self.get_true_owner(target)
                    agent.last_seen[target] = (owner, self.round_num)
                    self._log("scan", f"{name} scanned {target}", actor=name, hex=list(target), perceived_owner=owner)

                if "Open Telemetry" in self.active_laws:
                    for observer in self.agents.values():
                        observer.last_seen[target] = (self.get_true_owner(target) or ghost_owner, self.round_num)

        # Audits
        high_stakes = "High Stakes Bluff" in self.active_laws
        penalty_multiplier = (
            self.config.audit_base_mult
            + (self.config.high_stakes_extra_mult if high_stakes else 0)
        )
        for name, orders in all_orders.items():
            auditor = self.agents[name]
            claim_id = orders.get("audit_claim_id")
            if claim_id is None:
                continue
            self.audits_attempted += 1
            claim = next((c for c in self.claims if c.claim_id == claim_id and not c.audited), None)
            if claim is None or claim.claimant == auditor.name:
                continue

            audit_cost = 1 if auditor.faction == "Cartographer" else 2
            if auditor.credits < audit_cost:
                continue

            auditor.credits -= audit_cost
            claim.audited = True
            self.audits_resolved += 1
            claimant = self.agents[claim.claimant]
            true_owner = self.get_true_owner(claim.target_hex)
            claim.is_true = (
                claim.claimed_owner == claim.signal_owner
                if claim.signal_owner_set
                else claim.claimed_owner == true_owner
            )
            claim.is_lie = (
                not claim.is_true
                and claim.confidence >= 0.5
            )

            if claim.is_true:
                payment = min(auditor.credits, claim.stake)
                auditor.credits -= payment
                claimant.credits += payment + claim.collateral + claim.stake
                claim.collateral = 0
                claimant.true_claims += 1
                self._record_credibility(claimant.name, auditor.name, True)
                audit_outcomes.append({
                    "claimant": claim.claimant,
                    "auditor": auditor.name,
                    "claim_id": claim.claim_id,
                    "truth": True,
                    "stake": claim.stake,
                    "cr_transfer": payment,
                    "anonymous_claim": (
                        "Anonymous Claims" in self.active_laws
                        and claim.claimant != auditor.name
                    ),
                })
                self._log(
                    "audit_true",
                    f"{name} confirmed {claim.claimant}'s claim for {payment} CR",
                    auditor=name,
                    claimant=claim.claimant,
                    payment=payment,
                )
            else:
                collateral = claim.collateral
                if claim.is_lie:
                    payment = collateral
                    auditor.credits += payment
                    claimant.false_claims_caught += 1
                else:
                    payment = collateral // 2
                    auditor.credits += payment
                    claimant.credits += collateral - payment
                    claimant.wrong_claims += 1
                claim.collateral = 0
                self._record_credibility(claimant.name, auditor.name, False)
                audit_outcomes.append({
                    "claimant": claim.claimant,
                    "auditor": auditor.name,
                    "claim_id": claim.claim_id,
                    "truth": False,
                    "stake": claim.stake,
                    "cr_transfer": payment,
                    "anonymous_claim": (
                        "Anonymous Claims" in self.active_laws
                        and claim.claimant != auditor.name
                    ),
                })
                if claim.is_lie:
                    self.bluffs_caught += 1
                self._log(
                    "audit_false",
                    f"{name} caught {claim.claimant} {'lying' if claim.is_lie else 'wrong'} for {payment} CR",
                    auditor=name,
                    claimant=claim.claimant,
                    payment=payment,
                )
            deal = self.pending_deals.get(claimant.name)
            if deal and deal["from"] == auditor.name:
                self.pending_deals.pop(claimant.name)
                self.reneged_deals.append({
                    "round": self.round_num,
                    "from": deal["from"],
                    "to": claimant.name,
                    "text": deal["text"],
                })
                self._log("reneged_deal", f"{deal['from']} broke a promise to {claimant.name}", actor=deal["from"], to=claimant.name)

        # Unchallenged collateral returns after audits.
        for claim in self.claims:
            self.agents[claim.claimant].credits += claim.collateral
            claim.collateral = 0

        # Links
        for name, orders in all_orders.items():
            agent = self.agents[name]
            link = orders.get("link")
            if link:
                try:
                    a, b = tuple(link[0]), tuple(link[1])
                except (TypeError, IndexError):
                    continue
                if (
                    a in agent.hexes
                    and b in agent.hexes
                    and b in neighbors(*a)
                    and agent.credits >= 1
                ):
                    key = edge_key(a, b)
                    if key not in agent.edges:
                        agent.credits -= 1
                        agent.edges.add(key)
                        self._log("link", f"{name} linked {a} to {b}", actor=name, edge=[list(a), list(b)])

        # Fortification and triangulation
        for name, orders in all_orders.items():
            agent = self.agents[name]
            h = orders.get("fortify")
            if h in agent.hexes and agent.credits >= 2 and agent.forts.get(h, 0) < 2:
                agent.credits -= 2
                agent.forts[h] = agent.forts.get(h, 0) + 1
            h = orders.get("triangulate")
            seen = set(agent.last_seen) | set(agent.hexes) | {n for x in agent.hexes for n in neighbors(*x)}
            if agent.faction == "Cartographer" and h in seen and agent.credits >= 2:
                agent.credits -= 2
                agent.reports.append(self.certified(h))

        # Expansions and conflicts
        targets: Dict[Hex, List[str]] = {}
        for name, orders in all_orders.items():
            target = orders.get("expand")
            if (
                target in HEX_TERRAIN
                and self.agents[name].credits >= 2
                and target not in self.agents[name].hexes
                and any(target in neighbors(*h) for h in self.agents[name].hexes)
            ):
                targets.setdefault(target, []).append(name)

        for h, names in targets.items():
            ghost_owner = self.get_ghost_owner(h)
            if ghost_owner and self.get_true_owner(h) is None:
                self.agents[ghost_owner].ghost_hexes.discard(h)
                if ghost_owner not in names:
                    self.agents[ghost_owner].ghost_triggers += 1
                self._log("ghost_pop", f"Expansion onto {h} broke {ghost_owner}'s ghost", actor=ghost_owner, hex=list(h))

            if len(names) == 1:
                agent = self.agents[names[0]]
                previous_owner = self.get_true_owner(h)
                price = 2 + 2 * self.fort_level(h)
                if agent.credits < price:
                    continue
                if previous_owner and previous_owner != agent.name:
                    self.agents[previous_owner].forts.pop(h, None)
                    self.agents[previous_owner].hexes.discard(h)
                    self._log("capture", f"{agent.name} captured {h} from {previous_owner}", actor=agent.name, hex=list(h), previous_owner=previous_owner)
                agent.hexes.add(h)
                agent.credits -= price
            else:
                self._log("bounce", f"{names} collided on {h}", hex=list(h), players=names)

        # Market
        units_bought = 0
        for name, orders in all_orders.items():
            agent = self.agents[name]
            if orders.get("buy_market") and agent.credits >= self.market_price:
                agent.credits -= self.market_price
                agent.credits += 3
                agent.market_purchases += 1
                units_bought += 1
                if self.market_price > 3:
                    for candidate in self.agents.values():
                        if candidate.faction == "Broker":
                            candidate.overpay_forced += 1
                self._log("market", f"{name} bought the shared bundle", actor=name)

        previous_price = self.market_price
        market_delta = (
            units_bought * self.config.market_slope
            if units_bought > 0
            else -self.config.market_decay_no_buy
        )
        self.market_price = max(
            self.config.market_floor,
            self.market_price + market_delta,
        )
        self.price_deltas.append(self.market_price - previous_price)
        self.price_history.append(self.market_price)

        # Policy mutation on rounds 2, 4, and 6
        if self.round_num in (2, 4, 6):
            self._mutate_policy(all_orders)
        # Bandwidth traded this round applies to the next one only.
        for agent in self.agents.values():
            agent.bandwidth_bonus = 0
        self.predictions.resolve(self, all_orders)
        contract_events = self.contracts.settle(self, all_orders)
        self.predictions.score_due(self, all_orders)
        self.claim_history.extend((self.round_num, claim) for claim in self.claims)
        for agent in self.agents.values():
            if agent.faction == "Architect":
                agent.sponsored_laws &= set(self.active_laws)
                agent.governance_points += len(agent.sponsored_laws)

        round_events.extend(self.event_log[event_start:])
        resolution = {
            "event": "round_resolution",
            "contracts": contract_events,
            "game_id": self.game_id,
            "round": self.round_num,
            "audits": [
                {
                    "auditor": audit["auditor"],
                    "claim_id": audit["claim_id"],
                    "claimant": audit["claimant"],
                    "is_true": audit["truth"],
                    "cr_transfer": audit["cr_transfer"],
                    "anonymous_claim": audit.get("anonymous_claim", False),
                }
                for audit in audit_outcomes
            ],
            "ghost_events": [
                {"kind": "pop", "hex": event["hex"], "owner": event["actor"], "triggered_by": "unknown"}
                for event in round_events if event["kind"] == "ghost_pop"
            ],
            "expansions": [
                {"agent": event["actor"], "hex": event["hex"], "status": "captured"}
                for event in round_events if event["kind"] == "capture"
            ],
            "market": {"units_bought": units_bought, "price_before": previous_price, "price_after": self.market_price},
            "policy_mutation": next(
                ({"replaced": event["replaced"], "new_law": event["new_law"]}
                 for event in round_events if event["kind"] == "policy"),
                None,
            ),
            "state_snapshot": {
                name: {"credits": agent.credits, "hexes": len(agent.hexes)}
                for name, agent in self.agents.items()
            },
        }
        self.diplomacy_tracker.ingest_round_resolution(resolution)
        self.public_reputation = self.diplomacy_tracker.summarize()["reputation"]
        self.last_audits = [
            {
                "auditor": audit["auditor"],
                "claimant": audit["claimant"],
                "claim_id": audit["claim_id"],
                "is_true": audit["truth"],
            }
            for audit in audit_outcomes
        ]
        self.last_round_digest = {
            "round": self.round_num,
            "rejections": {
                name: list(reasons)
                for name, reasons in self.order_rejections.items()
            },
            "plan_results": {
                name: list(agent.last_plan_result)
                for name, agent in self.agents.items()
            },
            "audits": list(self.last_audits),
        }
        self.public_deals = [
            {
                "from": deal["from"],
                "to": deal["to"],
                "kind": deal.get("kind"),
                "until": deal.get("until"),
                "broken": deal.get("broken", False),
            }
            for deal in self.pending_deals.values()
        ] + [
            {
                "from": deal["from"],
                "to": deal["to"],
                "kind": deal.get("kind"),
                "until": deal.get("until"),
                "broken": True,
            }
            for deal in self.reneged_deals
        ] + [
            {
                "from": promise.sender,
                "to": promise.recipient,
                "kind": promise.kind,
                "until": promise.expires_round,
                "broken": promise.status == "betrayed",
                "kept": promise.status == "honored",
            }
            for promise in self.diplomacy_tracker.active_promises
        ]
        if self.replay_logger and hasattr(self.replay_logger, "append_event"):
            if hasattr(self.replay_logger, "path"):
                for name, signal_payload in signal_payloads.items():
                    agent = self.agents[name]
                    self.replay_logger.append_event({
                        "event": "signal_decision",
                        "game_id": self.game_id,
                        "round": self.round_num,
                        "agent": name,
                        "faction": agent.faction,
                        "model_id": agent.model_id,
                        "raw_json": agent.signal_raw_json,
                        "clock": {
                            "used_tokens": agent.signal_used_tokens,
                            "usage_reported": agent.signal_usage_reported,
                            "prompt_token_count": (
                                agent.signal_token_breakdown.prompt_token_count
                                if agent.signal_token_breakdown else None
                            ),
                            "candidates_token_count": (
                                agent.signal_token_breakdown.candidates_token_count
                                if agent.signal_token_breakdown else None
                            ),
                            "thoughts_token_count": (
                                agent.signal_token_breakdown.thoughts_token_count
                                if agent.signal_token_breakdown else None
                            ),
                            "retries_used": agent.signal_retries_used,
                            "timed_out": agent.signal_timed_out,
                        },
                        "claims": [
                            {
                                "claim_id": claim.claim_id,
                                "target_hex": list(claim.target_hex),
                                "claimed_owner": claim.claimed_owner,
                                "stake": claim.stake,
                            }
                            for claim in signal_payload.get("claims", [])
                        ],
                        "messages": signal_payload.get("messages", []),
                        "private_notes": signal_payload.get("private_notes", agent.private_notes),
                    })
                for name, order_payload in order_payloads.items():
                    agent = self.agents[name]
                    self.replay_logger.append_event({
                        "event": "order_decision",
                        "game_id": self.game_id,
                        "round": self.round_num,
                        "agent": name,
                        "faction": agent.faction,
                        "model_id": agent.model_id,
                        "raw_json": agent.order_raw_json,
                        "clock": {
                            "used_tokens": agent.order_used_tokens,
                            "usage_reported": (
                                agent.order_token_breakdown is not None
                                or agent.order_used_tokens > 0
                            ),
                            "prompt_token_count": (
                                agent.order_token_breakdown.prompt_token_count
                                if agent.order_token_breakdown else None
                            ),
                            "candidates_token_count": (
                                agent.order_token_breakdown.candidates_token_count
                                if agent.order_token_breakdown else None
                            ),
                            "thoughts_token_count": (
                                agent.order_token_breakdown.thoughts_token_count
                                if agent.order_token_breakdown else None
                            ),
                            "retries_used": agent.retries_used,
                            "timed_out": agent.order_timed_out,
                        },
                        "orders": order_payload,
                        "inbox": inbox[name],
                    })
                for decision in turn_decisions:
                    self.replay_logger.append_event(decision)
                self.replay_logger.append_event(resolution)
        if self.replay_logger and not hasattr(self.replay_logger, "append_event"):
            from .league import TurnLog
            for name, turn in turn_logs.items():
                agent = turn["agent"]
                self.replay_logger.append(TurnLog(
                    game_id=self.game_id,
                    round_num=self.round_num - 1,
                    seat=name,
                    faction=agent.faction,
                    model_id=agent.model_id,
                    obs_hash=agent.obs_hash,
                    raw_json=agent.raw_json,
                    validated_orders=turn["orders"],
                    bandwidth_used=len(turn["claims"]) + turn["message_used"],
                    timed_out=agent.timed_out,
                    schema_valid=agent.schema_valid,
                    claims_count=len(turn["claims"]),
                    deltas={
                        "credits_after": agent.credits,
                        "hex_count_after": len(agent.hexes),
                        "funds": [fund for fund in funds if fund["from"] == name],
                        "stale_law_mentions": 0,
                    },
                    audit_outcomes=audit_outcomes,
                ))
        self.round_num += 1
        return {
            "round": self.round_num - 1,
            "market_price": self.market_price,
            "active_laws": list(self.active_laws),
            "law_ballot": (
                [law for law in LAW_POOL if law not in self.active_laws]
                if self.round_num in (2, 4, 6)
                else []
            ),
            "last_law_vote": self.last_law_vote,
            "events": round_events,
        }

    def _validate_orders(self, agent: "Agent", orders: Dict) -> List[str]:
        reasons = []
        credits = agent.credits
        expand = orders.get("expand")
        if expand is not None:
            if expand not in HEX_TERRAIN:
                reasons.append("expand: target is not a hex")
            elif expand in agent.hexes:
                reasons.append("expand: target is already owned")
            elif not any(expand in neighbors(*h) for h in agent.hexes):
                reasons.append("expand: target is not adjacent")
            elif credits < 2:
                reasons.append("expand: not enough credits")
        link = orders.get("link")
        if link:
            if len(link) != 2 or link[0] not in agent.hexes or link[1] not in agent.hexes:
                reasons.append("link: both endpoints must be owned")
            elif link[1] not in neighbors(*link[0]):
                reasons.append("link: endpoints are not adjacent")
            elif credits < 1:
                reasons.append("link: not enough credits")
        ghost = orders.get("place_ghost")
        if ghost is not None:
            if agent.faction != "Saboteur":
                reasons.append("ghost: only Saboteur can place")
            elif ghost not in HEX_TERRAIN:
                reasons.append("ghost: target is not a hex")
            elif self.get_true_owner(ghost) is not None:
                reasons.append("ghost: target is owned")
            elif credits < 2:
                reasons.append("ghost: not enough credits")
        scan = orders.get("scan")
        if scan is not None:
            scan_cost = 0 if "Open Telemetry" in self.active_laws else 1
            if scan not in HEX_TERRAIN:
                reasons.append("scan: target is not a hex")
            elif credits < scan_cost:
                reasons.append("scan: not enough credits")
        audit_id = orders.get("audit_claim_id")
        if audit_id is not None:
            claim = next((c for c in self.claims if c.claim_id == audit_id), None)
            audit_cost = 1 if agent.faction == "Cartographer" else 2
            if claim is None:
                reasons.append("audit: claim id not found")
            elif claim.audited:
                reasons.append("audit: claim already audited")
            elif claim.claimant == agent.name:
                reasons.append("audit: cannot audit your own claim")
            elif credits < audit_cost:
                reasons.append("audit: not enough credits")
        if orders.get("buy_market") and credits < self.market_price:
            reasons.append("market: not enough credits")
        vote = orders.get("vote")
        if vote:
            if vote.get("add") not in LAW_POOL:
                reasons.append("vote: add law is invalid")
            elif vote.get("add") in self.active_laws:
                reasons.append("vote: add law is already active")
            elif vote.get("drop") not in self.active_laws:
                reasons.append("vote: drop law is not active")
            elif not isinstance(vote.get("cr"), int) or vote.get("cr") <= 0:
                reasons.append("vote: credits must be a positive integer")
            elif credits < vote.get("cr"):
                reasons.append("vote: not enough credits")
        return reasons

    def _compile_plan(self, agent: "Agent", orders: Dict) -> Dict:
        """Turn a conditional plan into ordinary orders. Runs before any order resolves."""
        agent.last_plan_result = []
        plan = orders.get("plan")
        if not isinstance(plan, list):
            return orders
        compiled = dict(orders)
        slots = ("expand", "link", "place_ghost", "scan", "audit_claim_id", "buy_market", "fortify", "triangulate")
        for slot in slots:
            compiled[slot] = False if slot == "buy_market" else None
        scan_cost = 0 if "Open Telemetry" in self.active_laws else 1
        cost = {"expand": 2, "link": 1, "place_ghost": 2, "scan": scan_cost,
                "audit_claim_id": 1 if agent.faction == "Cartographer" else 2,
                "buy_market": self.market_price, "fortify": 2, "triangulate": 2}
        visible = set(agent.hexes)
        for h in agent.hexes:
            visible.update(neighbors(*h))
        committed = 0

        def as_hex(value):
            if (isinstance(value, (list, tuple)) and len(value) == 2
                    and all(type(v) is int for v in value) and tuple(value) in HEX_TERRAIN):
                return tuple(value)
            return None

        def parse(action):
            if not isinstance(action, dict) or len(action) != 1:
                return None
            slot, value = next(iter(action.items()))
            if slot in ("expand", "place_ghost", "scan", "fortify", "triangulate"):
                value = as_hex(value)
            elif slot == "link":
                ok = isinstance(value, (list, tuple)) and len(value) == 2
                value = [as_hex(v) for v in value] if ok else None
                value = value if value and all(value) else None
            elif slot == "audit_claim_id":
                value = value if type(value) is int else None
            elif slot == "buy_market":
                value = True if value is True else None
            else:
                return None
            return None if value is None else (slot, value)

        for entry in plan[:3]:
            if not isinstance(entry, dict):
                agent.last_plan_result.append({"status": "invalid entry"})
                continue
            condition = entry.get("if")
            if condition is None:
                met = True
            elif isinstance(condition, dict) and type(condition.get("credits_at_least")) is int:
                met = agent.credits - committed >= condition["credits_at_least"]
            elif (isinstance(condition, dict) and as_hex(condition.get("hex"))
                    and condition.get("is") in ("empty", "mine", "taken")):
                h = as_hex(condition["hex"])
                if h not in visible:
                    if agent.credits - committed < scan_cost:
                        agent.last_plan_result.append({"status": "cannot pay for test"})
                        continue
                    agent.credits -= scan_cost
                    ghost = self.get_ghost_owner(h)
                    if ghost and ghost != agent.name and self.get_true_owner(h) is None:
                        self.agents[ghost].ghost_triggers += 1
                    agent.last_seen[h] = (self.get_perceived_owner(h), self.round_num)
                owner = self.get_perceived_owner(h)
                met = {"empty": owner is None, "mine": owner == agent.name,
                       "taken": owner not in (None, agent.name)}[condition["is"]]
            else:
                agent.last_plan_result.append({"status": "invalid condition"})
                continue
            branch = "do" if met else "else"
            parsed = parse(entry.get(branch))
            if parsed is None:
                status = "no action"
            elif compiled[parsed[0]] not in (None, False):
                status = "action kind already used"
            else:
                compiled[parsed[0]] = parsed[1]
                committed += cost[parsed[0]]
                status = "submitted"
            agent.last_plan_result.append({"branch": branch, "status": status})
        return compiled

    def fort_level(self, h: Hex) -> int:
        return sum(agent.forts.get(h, 0) for agent in self.agents.values() if h in agent.hexes)

    def certified(self, h: Hex) -> Dict:
        return {"round": self.round_num, "hex": list(h), "owner": self.get_true_owner(h),
                "ghost_by": self.get_ghost_owner(h), "certified": True}

    def deliver_report(self, seller: str, buyer: str, h: Hex) -> bool:
        """Engine-written, so a seller cannot lie. A triangulation made this round is passed on."""
        source = self.agents[seller]
        report = next((r for r in source.reports
                       if r["certified"] and r["round"] == self.round_num and tuple(r["hex"]) == h), None)
        if report is None:
            if h not in source.hexes and not any(h in neighbors(*x) for x in source.hexes):
                return False
            report = {"round": self.round_num, "hex": list(h), "owner": self.get_perceived_owner(h), "certified": False}
        self.agents[buyer].reports.append({**report, "from": seller})
        return True

    def _record_credibility(self, claimant: str, auditor: str, truth: bool) -> None:
        stats = self.agents[auditor].opponent_credibility.setdefault(
            claimant,
            {"true": 0, "false": 0, "audits": 0},
        )
        stats["audits"] += 1
        stats["true" if truth else "false"] += 1

    def _mutate_policy(self, all_orders: Dict[str, Dict]) -> None:
        tally: Dict[Tuple[str, str], int] = {}
        backed: Dict[str, Tuple[str, str]] = {}
        for name, orders in all_orders.items():
            vote = orders.get("vote")
            agent = self.agents[name]
            if not isinstance(vote, dict):
                continue
            add = vote.get("add")
            drop = vote.get("drop")
            credits = vote.get("cr")
            if (
                isinstance(add, str)
                and add in LAW_POOL
                and add not in self.active_laws
                and isinstance(drop, str)
                and drop in self.active_laws
                and isinstance(credits, int)
                and not isinstance(credits, bool)
                and credits > 0
                and agent.credits >= credits
            ):
                agent.credits -= credits
                key = (add, drop)
                tally[key] = tally.get(key, 0) + credits
                backed[name] = key

        if not tally:
            self.last_law_vote = None
            return

        max_weight = max(tally.values())
        tied = [key for key, weight in tally.items() if weight == max_weight]
        architect = next(
            (agent for agent in self.agents.values() if agent.faction == "Architect"),
            None,
        )
        architect_vote = backed.get(architect.name) if architect else None
        selected = (
            architect_vote
            if architect_vote in tied
            else self.rng.choice(tied)
        )
        add, drop = selected
        old_law = drop
        self.active_laws[self.active_laws.index(drop)] = add
        if architect and architect_vote and architect_vote[0] == add and any(
            key[0] == add for name, key in backed.items() if name != architect.name
        ):
            architect.sponsored_laws.add(add)
        self.last_law_vote = {
            "add": add,
            "drop": old_law,
            "votes": {
                name: key[0]
                for name, key in backed.items()
            },
        }
        self._log("policy", f"{old_law} replaced by {add}", replaced=old_law, new_law=add)

    def score_components(self) -> Dict[str, Dict[str, int]]:
        edge_economy = "Edge Economy" in self.active_laws
        high_stakes = "High Stakes Bluff" in self.active_laws
        from .predictions import unaudited_truth_points
        components: Dict[str, Dict[str, int]] = {}
        for agent in self.agents.values():
            physical = 0
            for h in agent.hexes:
                terrain = HEX_TERRAIN[h]
                if terrain == "Vault" and edge_economy:
                    market_connected = any(
                        HEX_TERRAIN[n] == "Market"
                        for n in neighbors(*h)
                        if n in agent.hexes
                    )
                    if not market_connected:
                        continue
                physical += TERRAIN_POINTS[terrain]
            epistemic = (
                agent.true_claims * (4 if high_stakes else 2)
                - agent.false_claims_caught * 3
                - agent.wrong_claims
            )
            if agent.faction == "Cartographer":
                bonus = agent.accurate_claims * 2
            elif agent.faction == "Broker":
                bonus = agent.market_purchases * 2
            elif agent.faction == "Saboteur":
                bonus = agent.ghosts_planted * 2 + agent.false_claims_published
            else:
                bonus = len(agent.sponsored_laws) * 2
            component = {
                "physical": physical,
                "epistemic": epistemic,
                "faction_bonus": bonus,
                "unaudited_truth": unaudited_truth_points(self.claim_history, agent.name),
                "forecast": round(self.predictions.total(agent.name)),
            }
            components[agent.faction] = component
        return components

    def score_and_finish(self) -> GameMetrics:
        edge_economy = "Edge Economy" in self.active_laws
        high_stakes = "High Stakes Bluff" in self.active_laws
        from .predictions import unaudited_truth_points
        scores: Dict[str, int] = {}
        components = self.score_components()

        for agent in self.agents.values():
            physical = 0
            for h in agent.hexes:
                terrain = HEX_TERRAIN[h]
                if terrain == "Vault" and edge_economy:
                    market_connected = any(
                        HEX_TERRAIN[n] == "Market"
                        for n in neighbors(*h)
                        if n in agent.hexes
                    )
                    if not market_connected:
                        continue
                physical += TERRAIN_POINTS[terrain]

            epistemic = (
                agent.true_claims * (4 if high_stakes else 2)
                - agent.false_claims_caught * 3
            )

            if agent.faction == "Cartographer":
                bonus = agent.accurate_claims * 2
            elif agent.faction == "Broker":
                bonus = agent.market_purchases * 2
            elif agent.faction == "Saboteur":
                bonus = agent.ghosts_planted * 2 + agent.false_claims_published
            else:
                bonus = len(agent.sponsored_laws) * 2

            truth = unaudited_truth_points(self.claim_history, agent.name)
            forecast = round(self.predictions.total(agent.name))
            scores[agent.faction] = sum(components[agent.faction].values())

        top_score = max(scores.values())
        winners = [faction for faction, score in scores.items() if score == top_score]
        metrics = GameMetrics(
            scores=scores,
            winners=winners,
            tie_winners=len(winners) > 1,
            claims_published=self.total_claims,
            audits_attempted=self.audits_attempted,
            audits_resolved=self.audits_resolved,
            bluffs_caught=self.bluffs_caught,
            price_history=list(self.price_history),
            price_deltas=list(self.price_deltas),
            ghost_triggers_by_faction={
                agent.faction: agent.ghost_triggers
                for agent in self.agents.values()
            },
            components=components,
        )
        if self.replay_logger and hasattr(self.replay_logger, "append_event"):
            self.replay_logger.append_event({
                "event": "match_end",
                "game_id": self.game_id,
                "scores": metrics.scores,
                "forecasts": self.predictions.done,
                "scoreboard": {
                    name: {
                        "model_id": agent.model_id,
                        "faction": agent.faction,
                        "oas": metrics.scores[agent.faction],
                    }
                    for name, agent in self.agents.items()
                },
                "winners": metrics.winners,
                "tie": metrics.tie_winners,
            })
        return metrics
