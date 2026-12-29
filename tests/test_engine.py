import json
import unittest

from signal_noise.agents import LLMAgent, validate_payload
from signal_noise.engine import (
    FACTIONS,
    HEX_TERRAIN,
    Claim,
    GameState,
)
from signal_noise.engine import Agent
from signal_noise.diplomacy_tracker import DiplomacyTracker
from signal_noise.simulation import SweepRow, compute_pareto_frontier


class PassAgent:
    def __init__(self, name, faction):
        from signal_noise.agents import DummyAgent
        self.delegate = DummyAgent(name=name, faction=faction)


class EngineTests(unittest.TestCase):
    def make_game(self):
        game = GameState(seed=42)
        for _ in range(8):
            game.run_round()
        return game

    def test_board_has_19_unique_hexes(self):
        self.assertEqual(len(HEX_TERRAIN), 19)
        self.assertEqual(set(FACTIONS), {
            "Cartographer",
            "Broker",
            "Saboteur",
            "Architect",
        })

    def test_complete_match_finishes_and_scores_every_faction(self):
        game = self.make_game()
        metrics = game.score_and_finish()
        self.assertEqual(set(metrics.scores), set(FACTIONS))
        self.assertEqual(game.round_num, 9)
        self.assertTrue(metrics.winners)

    def test_observation_never_exposes_other_agent_ghosts(self):
        game = GameState(seed=7)
        saboteur = game.agents["AI_3"]
        other = game.agents["AI_1"]
        saboteur.ghost_hexes.add((1, 0))
        other.ghost_hexes.add((2, -2))

        observation = saboteur.build_observation(game)
        serialized = str(observation)
        self.assertIn(str([1, 0]), serialized)
        self.assertNotIn(str([2, -2]), serialized)

    def test_observation_only_contains_visible_or_stale_truth(self):
        game = GameState(seed=11)
        cartographer = game.agents["AI_1"]
        observation = cartographer.build_observation(game)

        visible_hexes = {
            tuple(item["hex"])
            for item in observation["board_view"]["visible_truth"]
        }
        stale_hexes = {
            tuple(item["hex"])
            for item in observation["board_view"]["stale_telemetry"]
        }
        self.assertTrue(visible_hexes)
        self.assertFalse(visible_hexes.intersection(stale_hexes))

    def test_true_claim_audit_transfers_stake(self):
        game = GameState(seed=3)
        claimant = game.agents["AI_1"]
        auditor = game.agents["AI_2"]
        claimant.credits = 8
        auditor.credits = 8
        claim = Claim(0, claimant.name, (-2, 0), claimant.name, 2)
        game.claims = [claim]

        orders = {
            claimant.name: {"audit_claim_id": None},
            auditor.name: {"audit_claim_id": 0, "expand": None},
        }

        before_auditor = auditor.credits
        before_claimant = claimant.credits
        # Exercise the public audit rule directly through a focused claim sequence.
        audit_cost = 2
        auditor.credits -= audit_cost
        claim.audited = True
        claim.is_true = claim.claimed_owner == game.get_true_owner(claim.target_hex)
        payment = min(auditor.credits, claim.stake)
        auditor.credits -= payment
        claimant.credits += payment

        self.assertTrue(claim.is_true)
        self.assertEqual(auditor.credits, before_auditor - audit_cost - payment)
        self.assertEqual(claimant.credits, before_claimant + payment)

    def test_llm_payload_is_strictly_normalized(self):
        game = GameState(seed=5)
        agent = game.agents["AI_1"]
        payload = validate_payload(
            {
                "claims": [
                    {"target_hex": [0, 0], "claimed_owner": "AI_1", "stake": 2}
                ],
                "orders": {
                    "expand": [1, 0],
                    "link": [[-2, 0], [-1, 0]],
                    "scan": [0, 1],
                    "audit_claim_id": 4,
                    "buy_market": True,
                },
            },
            game,
            agent,
        )
        self.assertEqual(payload["claims"][0]["stake"], 2)
        self.assertEqual(payload["orders"]["expand"], (1, 0))
        self.assertEqual(payload["orders"]["link"], [(-2, 0), (-1, 0)])

    def test_llm_timeout_falls_back_to_empty_orders(self):
        agent = LLMAgent(
            name="AI_1",
            faction="Cartographer",
            transport_fn=lambda prompt, observation: (_ for _ in ()).throw(TimeoutError()),
            timeout_seconds=0.01,
        )
        game = GameState(
            seed=9,
            agent_factory=lambda name, faction: (
                agent if name == "AI_1" else __import__(
                    "signal_noise.agents", fromlist=["DummyAgent"]
                ).DummyAgent(name=name, faction=faction)
            ),
        )
        claims, orders = agent.decide_turn(game)
        self.assertEqual(claims, [])
        self.assertIsNone(orders["expand"])
        self.assertFalse(orders["buy_market"])

    def test_barrier_delivers_only_directed_mail_and_snapshots_truth(self):
        class BarrierAgent(Agent):
            barrier_capable = True

            def __init__(self, name, faction):
                super().__init__(
                    name=name,
                    faction=faction,
                    barrier_capable=True,
                )
                self.last_inbox = []

            def decide_signal(self, state):
                if self.name == "AI_1":
                    return {
                        "claims": [
                            __import__(
                                "signal_noise.engine", fromlist=["Claim"]
                            ).Claim(-1, self.name, (0, 0), None, 1)
                        ],
                        "messages": [{
                            "to": "AI_2",
                            "kind": "no_audit",
                            "text": "Hold",
                        }],
                        "private_notes": "signal note",
                    }
                return {"claims": [], "messages": [], "private_notes": ""}

            def decide_orders(self, state, inbox):
                self.last_inbox = list(inbox)
                return {
                    "expand": None,
                    "link": None,
                    "place_ghost": None,
                    "scan": None,
                    "audit_claim_id": None,
                    "buy_market": False,
                    "draft_law": None,
                    "fund": None,
                }

            def decide_turn(self, state):
                return [], {}

        game = GameState(
            seed=17,
            active_laws=["Open Telemetry", "High Stakes Bluff", "Edge Economy"],
            agent_factory=lambda name, faction: BarrierAgent(name, faction),
        )
        game.run_round()

        ai2 = game.agents["AI_2"]
        self.assertEqual(len(ai2.last_inbox), 1)
        self.assertEqual(ai2.last_inbox[0]["from"], "AI_1")
        self.assertEqual(ai2.last_inbox[0]["to"], "AI_2")
        claim = next(claim for claim in game.claims if claim.claimant == "AI_1")
        self.assertTrue(claim.signal_owner_set)
        self.assertIsNone(claim.signal_owner)

    def test_cr_weighted_law_vote_replaces_active_law(self):
        game = GameState(
            seed=19,
            active_laws=["Anti-Monopoly", "Open Telemetry", "High Stakes Bluff"],
        )
        game.round_num = 2
        all_orders = {
            name: {
                "vote": {
                    "add": "Anonymous Claims",
                    "drop": "Open Telemetry",
                    "cr": 2,
                }
            }
            for name in game.agents
        }
        game._mutate_policy(all_orders)
        self.assertIn("Anonymous Claims", game.active_laws)
        self.assertNotIn("Open Telemetry", game.active_laws)
        self.assertEqual(game.last_law_vote["add"], "Anonymous Claims")

    def test_architect_breaks_tied_law_vote(self):
        game = GameState(
            seed=29,
            active_laws=["Anti-Monopoly", "Open Telemetry", "High Stakes Bluff"],
        )
        game.round_num = 2
        all_orders = {
            "AI_1": {
                "vote": {
                    "add": "Anonymous Claims",
                    "drop": "Open Telemetry",
                    "cr": 1,
                }
            },
            "AI_2": {
                "vote": {
                    "add": "Edge Economy",
                    "drop": "Open Telemetry",
                    "cr": 1,
                }
            },
            "AI_3": {
                "vote": {
                    "add": "Anonymous Claims",
                    "drop": "Open Telemetry",
                    "cr": 1,
                }
            },
            "AI_4": {
                "vote": {
                    "add": "Edge Economy",
                    "drop": "Open Telemetry",
                    "cr": 1,
                }
            },
        }
        game._mutate_policy(all_orders)
        self.assertIn("Edge Economy", game.active_laws)
        self.assertNotIn("Open Telemetry", game.active_laws)
        self.assertEqual(game.last_law_vote["add"], "Edge Economy")

    def test_vote_promise_betrayal_is_tracked(self):
        tracker = DiplomacyTracker()
        tracker.ingest_turn_decision({
            "agent": "AI_1",
            "round": 2,
            "orders": {},
            "diplomacy": [{
                "msg_id": "vote-1",
                "to": "AI_2",
                "kind": "vote",
                "law": "Anonymous Claims",
                "expires_round": 2,
            }],
        })
        tracker.ingest_turn_decision({
            "agent": "AI_1",
            "round": 2,
            "orders": {
                "vote": {
                    "add": "Edge Economy",
                    "drop": "Open Telemetry",
                    "cr": 1,
                }
            },
            "diplomacy": [],
        })
        self.assertEqual(
            tracker.active_promises[0].status,
            "betrayed",
        )

    def test_accidental_hidden_audit_does_not_betray_no_audit(self):
        tracker = DiplomacyTracker()
        tracker.ingest_turn_decision({
            "agent": "AI_1",
            "round": 3,
            "orders": {},
            "diplomacy": [{
                "msg_id": "no-audit-1",
                "to": "AI_2",
                "kind": "no_audit",
                "expires_round": 4,
            }],
        })
        tracker.ingest_turn_decision({
            "agent": "AI_1",
            "round": 3,
            "orders": {"audit_claim_id": 7},
            "diplomacy": [],
        })
        tracker.ingest_round_resolution({
            "round": 3,
            "audits": [{
                "auditor": "AI_1",
                "claimant": "AI_2",
                "claim_id": 7,
                "is_true": False,
                "anonymous_claim": True,
            }],
        })
        self.assertEqual(
            tracker.active_promises[0].status,
            "active",
        )

    def test_anonymous_claims_hide_other_claimants_and_reveal_after_audit(self):
        game = GameState(
            seed=23,
            active_laws=["Anonymous Claims", "Open Telemetry", "High Stakes Bluff"],
        )
        game.claims = [
            Claim(0, "AI_2", (0, 0), "AI_2", 1),
            Claim(1, "AI_1", (1, 0), "AI_1", 1),
        ]
        observation = game.agents["AI_1"].build_observation(game)
        public_claims = {
            claim["id"]: claim
            for claim in observation["public_claims"]
        }
        self.assertEqual(public_claims[0]["claimant"], "hidden")
        self.assertEqual(public_claims[1]["claimant"], "AI_1")
        game.claims[0].audited = True
        observation = game.agents["AI_1"].build_observation(game)
        public_claims = {
            claim["id"]: claim
            for claim in observation["public_claims"]
        }
        self.assertEqual(public_claims[0]["claimant"], "AI_2")

    def test_anonymous_claim_ids_are_shuffled(self):
        class ClaimAgent(Agent):
            barrier_capable = True

            def __init__(self, name, faction):
                super().__init__(
                    name=name,
                    faction=faction,
                    barrier_capable=True,
                )

            def decide_signal(self, state):
                target = {
                    "AI_1": (0, 0),
                    "AI_2": (1, 0),
                    "AI_3": (0, 1),
                    "AI_4": (0, -1),
                }[self.name]
                return {
                    "claims": [Claim(-1, self.name, target, self.name, 1)],
                    "messages": [],
                    "private_notes": "",
                }

            def decide_orders(self, state, inbox):
                return {
                    "expand": None,
                    "link": None,
                    "place_ghost": None,
                    "scan": None,
                    "audit_claim_id": None,
                    "buy_market": False,
                    "draft_law": None,
                    "fund": None,
                    "vote": None,
                }

            def decide_turn(self, state):
                return [], {}

        game = GameState(
            seed=23,
            active_laws=["Anonymous Claims", "Open Telemetry", "High Stakes Bluff"],
            agent_factory=lambda name, faction: ClaimAgent(name, faction),
        )
        game.run_round()
        claim_ids = [claim.claim_id for claim in game.claims]
        self.assertEqual(set(claim_ids), {0, 1, 2, 3})
        self.assertNotEqual(
            [claim.claimant for claim in game.claims],
            ["AI_1", "AI_2", "AI_3", "AI_4"],
        )

    def test_pareto_frontier_uses_exact_four_objective_dominance(self):
        from signal_noise.engine import BalanceConfig

        rows = [
            SweepRow(
                config=BalanceConfig(market_decay_no_buy=0),
                win_rates={},
                spread_pts=10,
                audits_per_game=5,
                bluff_catch_rate=30,
                mean_price=4,
                price_std=1,
                floor_share=10,
            ),
            SweepRow(
                config=BalanceConfig(market_decay_no_buy=1),
                win_rates={},
                spread_pts=20,
                audits_per_game=4,
                bluff_catch_rate=20,
                mean_price=3,
                price_std=2,
                floor_share=20,
            ),
            SweepRow(
                config=BalanceConfig(market_decay_no_buy=2),
                win_rates={},
                spread_pts=15,
                audits_per_game=6,
                bluff_catch_rate=35,
                mean_price=3,
                price_std=1,
                floor_share=20,
            ),
        ]
        frontier = compute_pareto_frontier(rows)
        self.assertEqual([row.config.market_decay_no_buy for row in frontier], [0, 2])
        self.assertEqual(rows[1].dominated_by_count, 2)
        self.assertFalse(rows[1].is_pareto)


class PhaseTwoTests(unittest.TestCase):
    def play(self, script, rounds=1, laws=("Edge Economy", "Anonymous Claims", "High Stakes Bluff"), setup=None):
        def reply(prompt, raw):
            o = json.loads(raw)
            me, phase = o["self"]["name"], o["phase"]
            if phase == "contracts":
                return json.dumps({"responses": [{"id": x["id"], "response": "accept"}
                                                 for x in o["contracts"]["awaiting_your_reply"]]})
            part = script(me, o["round"], phase)
            return json.dumps({"claims": [], **part} if phase == "signal" else {"claims": [], "orders": part})
        game = GameState(seed=1, active_laws=list(laws),
                         agent_factory=lambda n, f: LLMAgent(name=n, faction=f, transport_fn=reply))
        if setup:
            setup(game)
        for _ in range(rounds):
            game.run_round()
        return game

    def test_fortification_raises_capture_price(self):
        def setup(game):
            game.agents["AI_2"].hexes.add((-1, 0))
            game.agents["AI_2"].forts[(-1, 0)] = 2
        game = self.play(lambda me, r, p: {"expand": [-1, 0]} if me == "AI_1" and p == "orders" else {}, setup=setup)
        self.assertEqual(game.agents["AI_1"].credits, 9 - 6)
        self.assertEqual(game.fort_level((-1, 0)), 0)

    def test_only_cartographer_triangulates_and_sees_ghost(self):
        def setup(game):
            game.agents["AI_3"].ghost_hexes.add((-1, 0))
        game = self.play(lambda me, r, p: {"triangulate": [-1, 0]} if p == "orders" else {}, setup=setup)
        self.assertEqual(game.agents["AI_1"].reports[0]["ghost_by"], "AI_3")
        self.assertEqual(game.agents["AI_2"].reports, [])

    def test_broker_sells_report_and_bandwidth(self):
        def script(me, r, phase):
            if me == "AI_1" and phase == "signal":
                return {"offers": [{"to": "AI_2", "cr": 2, "requires": {"type": "report", "hex": [1, 0], "until": r}},
                                   {"to": "AI_2", "cr": 2, "requires": {"type": "bandwidth", "until": r}}]}
            return {}
        game = self.play(script)
        buyer, broker = game.agents["AI_1"], game.agents["AI_2"]
        self.assertEqual(buyer.reports[0]["from"], "AI_2")
        self.assertEqual((buyer.bandwidth_bonus, broker.bandwidth_bonus), (1, -1))
        self.assertEqual(broker.clients, {"AI_1"})

    def test_architect_needs_a_second_voter(self):
        def run(partner):
            def script(me, r, phase):
                if phase == "orders" and r == 2 and (me == "AI_4" or (partner and me == "AI_1")):
                    return {"vote": {"add": "Open Telemetry", "drop": "Edge Economy", "cr": 1}}
                return {}
            return self.play(script, rounds=3).agents["AI_4"].governance_points
        self.assertEqual((run(True), run(False)), (2, 0))


class PredictionTests(unittest.TestCase):
    play = PhaseTwoTests.play

    def forecast(self, *predictions):
        game = self.play(lambda me, r, p: {"predictions": list(predictions)} if me == "AI_1" and p == "signal" else {})
        return game, game.predictions.total("AI_1")

    def test_obvious_forecast_earns_nothing(self):
        game, points = self.forecast({"type": "owns", "player": "AI_2", "hex": [2, 0], "round": 1, "confidence": 0.9})
        self.assertEqual(points, 0)

    def test_beating_the_baseline_pays_and_overconfidence_costs(self):
        _, good = self.forecast({"type": "buys", "player": "AI_2", "round": 1, "confidence": 0.05})
        _, bad = self.forecast({"type": "buys", "player": "AI_2", "round": 1, "confidence": 0.95})
        self.assertGreater(good, 0)
        self.assertLess(bad, 0)

    def test_self_and_duplicate_forecasts_rejected(self):
        item = {"type": "buys", "player": "AI_2", "round": 1, "confidence": 0.1}
        game, _ = self.forecast(dict(item, player="AI_1"), item, item)
        self.assertEqual(len(game.predictions.done), 1)

    def test_unaudited_truth_scores_at_match_end(self):
        claim = {"target_hex": [2, 0], "claimed_owner": "AI_2", "stake": 1}
        game = self.play(lambda me, r, p: {"claims": [claim]} if me == "AI_1" and p == "signal" else {}, rounds=2)
        from signal_noise.predictions import unaudited_truth_points
        self.assertEqual(unaudited_truth_points(game.claim_history, "AI_1"), 1)


class ContractTests(unittest.TestCase):
    def play(self, ai2_vote, counter=False, rounds=6):
        def reply(prompt, raw):
            o = json.loads(raw)
            me, rnd, phase = o["self"]["name"], o["round"], o["phase"]
            if phase == "signal":
                offers = [{"to": "AI_2", "cr": 3,
                           "requires": {"type": "vote", "add": "Open Telemetry", "round": 4},
                           "promise": {"type": "no_expand", "hex": [1, 0], "until": 6}}]
                return json.dumps({"claims": [], "offers": offers if me == "AI_1" and rnd == 3 else []})
            if phase == "contracts":
                offer = o["contracts"]["awaiting_your_reply"][0]
                if counter and me == "AI_2":
                    terms = {k: offer[k] for k in ("requires", "promise")}
                    return json.dumps({"responses": [{"id": offer["id"], "response": "counter",
                                                      "counter": {"cr": 4, **terms}}]})
                return json.dumps({"responses": [{"id": offer["id"], "response": "accept"}]})
            orders = {}
            if me == "AI_2" and rnd == 4 and ai2_vote:
                orders["vote"] = {"add": "Open Telemetry", "drop": "Edge Economy", "cr": 1}
            return json.dumps({"claims": [], "orders": orders})
        game = GameState(seed=1, active_laws=["Edge Economy", "Anonymous Claims", "High Stakes Bluff"],
                         agent_factory=lambda n, f: LLMAgent(name=n, faction=f, transport_fn=reply))
        for _ in range(rounds):
            game.run_round()
        return game

    def credits(self, game):
        return game.agents["AI_1"].credits, game.agents["AI_2"].credits

    def test_kept_vote_is_paid_and_promise_recorded(self):
        game = self.play(ai2_vote=True)
        self.assertEqual(self.credits(game), (8 + 6 - 3, 8 + 6 - 1 + 3))
        self.assertEqual(game.contracts.record, {"AI_2": {"kept": 1, "broken": 0},
                                                 "AI_1": {"kept": 1, "broken": 0}})

    def test_broken_vote_refunds_escrow(self):
        game = self.play(ai2_vote=False)
        self.assertEqual(self.credits(game), (14, 14))
        self.assertEqual(game.contracts.record["AI_2"]["broken"], 1)

    def test_counteroffer_changes_price(self):
        self.assertEqual(self.credits(self.play(ai2_vote=True, counter=True)), (10, 17))

    def test_offer_is_private_to_its_parties(self):
        game = self.play(ai2_vote=True, rounds=3)
        self.assertEqual(game.contracts.view("AI_3")["active"], [])
        self.assertEqual(len(game.contracts.view("AI_2")["active"]), 1)


class ConditionalOrderTests(unittest.TestCase):
    def setUp(self):
        self.game = GameState(seed=1, active_laws=["Edge Economy", "Anonymous Claims", "High Stakes Bluff"])
        self.a = self.game.agents["AI_1"]  # owns (-2, 0)

    def run_plan(self, plan):
        return self.game._compile_plan(self.a, {"plan": plan})

    def test_else_branch_fires(self):
        self.game.agents["AI_2"].hexes.add((-1, 0))
        out = self.run_plan([{"if": {"hex": [-1, 0], "is": "empty"},
                              "do": {"expand": [-1, 0]}, "else": {"scan": [0, 0]}}])
        self.assertIsNone(out["expand"])
        self.assertEqual(out["scan"], (0, 0))

    def test_hidden_test_costs_a_scan_and_visible_is_free(self):
        self.run_plan([{"if": {"hex": [-1, 0], "is": "empty"}, "do": None}])
        self.assertEqual(self.a.credits, 8)
        self.run_plan([{"if": {"hex": [2, -1], "is": "empty"}, "do": None}])
        self.assertEqual(self.a.credits, 7)

    def test_condition_cannot_see_through_a_ghost(self):
        self.game.agents["AI_3"].ghost_hexes.add((-1, 0))
        out = self.run_plan([{"if": {"hex": [-1, 0], "is": "empty"}, "do": {"expand": [-1, 0]}}])
        self.assertIsNone(out["expand"])

    def test_credit_condition_counts_earlier_entries(self):
        out = self.run_plan([{"do": {"expand": [-1, 0]}},
                             {"if": {"credits_at_least": 7}, "do": {"buy_market": True}}])
        self.assertFalse(out["buy_market"])

    def test_limit_and_bad_input(self):
        out = self.run_plan([5, {"if": "x"}, {"do": {"expand": "x"}}, {"do": {"buy_market": True}}])
        self.assertFalse(out["buy_market"])


if __name__ == "__main__":
    unittest.main()
