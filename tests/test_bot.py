"""Tests : gestion du risque, comptabilité, stratégies et simulation complète hors ligne."""
import math
import re
import os
import tempfile
import random
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

import yaml

from bot import avantage, brain, evolution, labo, regrets, risk, state
from bot.broker import PaperBroker
from bot.indicators import crossed_up_recently, ema, rsi
from bot.main import run_once
from bot.strategies import memecoins

CFG = yaml.safe_load(open("config.yaml", encoding="utf-8"))

# les tests n'écrivent jamais dans la vraie mémoire du bot
regrets.PATH = os.path.join(tempfile.gettempdir(), "memebot_test_regrets.json")
evolution.PATH = os.path.join(tempfile.gettempdir(), "memebot_test_evolution.json")


def fresh():
    return state.new_state(CFG)


class TestRisk(unittest.TestCase):
    def test_position_size_risk_and_caps(self):
        st = fresh()
        st["markets"]["crypto"]["cash"] = 400  # crypto = 400 $
        # risque 1 % = 4 $, stop à 10 % -> ~40 $ de position
        qty = risk.position_size(st, CFG, "crypto", 100, 90, {}, 0.26, 0.1)
        fill = 100 * 1.001
        self.assertAlmostEqual(qty * (fill - 90), 4, delta=0.01)
        # stop très serré -> plafonné à 30 % du capital crypto
        qty = risk.position_size(st, CFG, "crypto", 100, 99.95, {}, 0.26, 0.1)
        self.assertAlmostEqual(qty * fill, 120, delta=0.01)
        # stop au-dessus du prix -> rien
        self.assertEqual(risk.position_size(st, CFG, "crypto", 100, 101, {}, 0.26, 0.1), 0)
        # trop petit -> rien
        st["markets"]["crypto"]["cash"] = 3
        self.assertEqual(risk.position_size(st, CFG, "crypto", 100, 90, {}, 0.26, 0.1), 0)

    def test_never_spend_more_than_cash(self):
        st = fresh()
        st["markets"]["memecoins"]["cash"] = 10
        qty = risk.position_size(st, CFG, "memecoins", 1, 0.8, {}, 0.3, 1)
        self.assertLessEqual(qty * 1.01 * 1.003, 10 + 1e-9)

    def test_daily_and_monthly_breakers(self):
        st = fresh()
        ok, _ = risk.update_periods(st, CFG, {})
        self.assertTrue(ok)
        st["markets"]["crypto"]["cash"] -= 35  # -3,5 % du total
        ok, why = risk.update_periods(st, CFG, {})
        self.assertFalse(ok)
        self.assertIn("jour", why)
        self.assertFalse(st["paused"])
        st["markets"]["actions"]["cash"] -= 80  # -11,5 % sur le mois
        ok, why = risk.update_periods(st, CFG, {})
        self.assertFalse(ok)
        self.assertTrue(st["paused"])

    def test_strategy_cut_on_negative_expectancy(self):
        st = fresh()
        for i in range(30):
            st["closed_trades"].append({"market": "crypto", "pnl": -1 if i % 3 else 1.5, "fees": 0})
        risk.judge_strategies(st, CFG)
        self.assertFalse(st["markets"]["crypto"]["enabled"])
        self.assertTrue(st["markets"]["actions"]["enabled"])


class TestBroker(unittest.TestCase):
    def test_round_trip_accounting(self):
        st = fresh()
        st["markets"]["crypto"]["cash"] = 400
        b = PaperBroker(st)
        b.buy("crypto", "BTC", 100, 1, 0.26, 0.1, 90, "test")
        cost = 100.1 * 1.0026
        self.assertAlmostEqual(st["markets"]["crypto"]["cash"], 400 - cost, places=6)
        b.sell("crypto", "BTC", 110, 0.26, 0.1, "test", fraction=0.5)
        b.sell("crypto", "BTC", 120, 0.26, 0.1, "test")
        proceeds = 0.5 * 109.89 * 0.9974 + 0.5 * 119.88 * 0.9974
        self.assertAlmostEqual(sum(t["pnl"] for t in st["closed_trades"]), proceeds - cost, places=6)
        self.assertAlmostEqual(st["markets"]["crypto"]["cash"], 400 - cost + proceeds, places=6)
        self.assertEqual(st["markets"]["crypto"]["positions"], {})


class TestIndicators(unittest.TestCase):
    def test_ema_rsi_cross(self):
        vals = list(range(1, 60))
        e = ema(vals, 10)
        self.assertIsNone(e[8])
        self.assertAlmostEqual(e[9], 5.5)
        self.assertEqual(rsi(vals, 14)[-1], 100.0)
        fast = [None, 1, 1, 2, 3]
        slow = [None, 2, 2, 1.5, 1.5]
        self.assertTrue(crossed_up_recently(fast, slow, 3))
        self.assertFalse(crossed_up_recently(slow, fast, 3))


GOOD_PAIR = {
    "baseToken": {"address": "MINT1", "symbol": "TEST"}, "priceUsd": "0.001",
    "liquidity": {"usd": 80000}, "pairCreatedAt": 5 * 3_600_000, "fdv": 800000,
    "volume": {"h1": 60000, "h6": 180000}, "txns": {"h1": {"buys": 400, "sells": 250}},
    "priceChange": {"h1": 15, "m5": 1}, "url": "https://dexscreener.com/solana/x",
}


class TestMemeFilters(unittest.TestCase):
    def test_pair_filters(self):
        now_ms = 10 * 3_600_000
        ok, _ = memecoins.check_pair(CFG["memecoins"], GOOD_PAIR, now_ms)
        self.assertTrue(ok)
        pump = dict(GOOD_PAIR, priceChange={"h1": 150, "m5": 3})
        self.assertFalse(memecoins.check_pair(CFG["memecoins"], pump, now_ms)[0])
        young = dict(GOOD_PAIR, pairCreatedAt=now_ms - 600_000)
        self.assertFalse(memecoins.check_pair(CFG["memecoins"], young, now_ms)[0])
        thin = dict(GOOD_PAIR, liquidity={"usd": 5000})
        self.assertFalse(memecoins.check_pair(CFG["memecoins"], thin, now_ms)[0])

    def test_rug_filters(self):
        c = CFG["memecoins"]
        self.assertTrue(memecoins.check_rug(c, {"risks": [{"name": "Mutable metadata", "level": "warn"}], "lpLockedPct": 100})[0])
        self.assertFalse(memecoins.check_rug(c, {"risks": [{"name": "Freeze Authority still enabled", "level": "warn"}]})[0])
        self.assertFalse(memecoins.check_rug(c, {"risks": [{"name": "Anything", "level": "danger"}]})[0])
        self.assertFalse(memecoins.check_rug(c, {"risks": [], "lpLockedPct": 20})[0])
        self.assertFalse(memecoins.check_rug(c, None)[0])


class FakeMarket:
    """Marchés synthétiques (marche aléatoire avec tendances) pour simuler des semaines de trading hors ligne."""

    def __init__(self, seed):
        self.rng = random.Random(seed)
        self.step = 0
        self.series = {}
        self.meme_prices = {}
        self.meme_liq = {}
        self.meme_born = {}
        self.meme_counter = 0

    def _path(self, key, n=800):
        if key not in self.series:
            p, out, drift = 100.0, [], 0
            for i in range(n + 3000):
                if i % 150 == 0:
                    drift = self.rng.choice([-0.004, 0.0, 0.006])
                p *= math.exp(drift + self.rng.gauss(0, 0.02))
                out.append(p)
            self.series[key] = out
        return self.series[key]

    def _candles(self, key, idx, step_s):
        path = self._path(key)
        return [dict(t=i * step_s, o=path[i - 1], h=max(path[i - 1], path[i]) * 1.005,
                     l=min(path[i - 1], path[i]) * 0.995, c=path[i], v=1000 + self.rng.random() * 2000)
                for i in range(max(1, idx - 720), idx)]

    def kraken_ohlc(self, pair, interval):
        idx = 800 + self.step // (16 if interval == 240 else 96)
        cs = self._candles(f"k{pair}{interval}", idx + 1, interval * 60)
        return cs[:-1], cs[-1]["c"]

    def yahoo_daily(self, sym):
        idx = 800 + self.step // 26
        cs = self._candles(f"y{sym}", idx, 86400)
        return cs, cs[-1]["c"]

    def dex_candidates(self):
        self.meme_counter += 1
        mint = f"M{self.meme_counter}"
        self.meme_prices[mint] = 0.001
        self.meme_liq[mint] = 80000
        self.meme_born[mint] = self.now_ms - 5 * 3_600_000
        return [mint]

    def dex_best_pairs(self, mints, prefer=None):
        out = {}
        for m in mints:
            if m not in self.meme_prices:
                continue
            if self.rng.random() < 0.01:  # rug
                del self.meme_prices[m]
                continue
            self.meme_prices[m] *= math.exp(self.rng.gauss(0.002, 0.08))
            out[m] = dict(GOOD_PAIR, baseToken={"address": m, "symbol": m},
                          priceUsd=str(self.meme_prices[m]), pairCreatedAt=self.meme_born[m],
                          liquidity={"usd": self.meme_liq[m]})
        return out

    def rugcheck_summary(self, mint):
        return {"risks": [] if self.rng.random() < 0.6 else [{"name": "Freeze Authority still enabled", "level": "warn"}],
                "lpLockedPct": 100}

    def roundtrip_loss_pct(self, mint):
        return self.rng.choice([2.0, 3.5, 40.0])


class TestSimulation(unittest.TestCase):
    def test_weeks_of_trading_invariants(self):
        for seed in range(3):
            fm = FakeMarket(seed)
            st = fresh()
            ny = ZoneInfo("America/New_York")
            for step in range(1200):
                fm.step = step
                fm.now_ms = 10_000_000_000 + step * 900_000
                day = step // 26
                now_ny = datetime(2026, 1, 5, 10, 0, tzinfo=ny).replace(day=1 + day % 28, hour=10 + (step % 26) // 4)
                st, prices, _, _ = run_once(CFG, st, src=fm,
                                            ctx_extra={"now_ny": now_ny, "now_ms": fm.now_ms})
                for m in state.MARKETS:
                    self.assertGreaterEqual(st["markets"][m]["cash"], -1e-6, f"cash négatif {m}")
                    self.assertLessEqual(len(st["markets"][m]["positions"]), CFG[m]["positions_max"])
            # identité comptable : équité = départ + P&L réalisé + P&L latent
            realized = sum(t["pnl"] for t in st["closed_trades"])
            unreal = 0
            for m in state.MARKETS:
                for sym, p in st["markets"][m]["positions"].items():
                    unreal += p["qty"] * prices.get(f"{m}:{sym}", p["last_price"]) - p["cost"]
            total = risk.total_equity(st, prices)
            self.assertAlmostEqual(total, CFG["capital_depart"] + realized + unreal, places=4)
            markets_traded = {t["market"] for t in st["closed_trades"]}
            print(f"seed {seed}: {len(st['closed_trades'])} trades {sorted(markets_traded)}, total {total:.2f}$, paused={st['paused']}")
            self.assertTrue(len(st["closed_trades"]) > 0)


MC = CFG["memecoins"]


class TestRegrets(unittest.TestCase):
    """🧪 Mémoire des regrets : apprendre des tokens que le bot n'a pas achetés."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.path = os.path.join(self.tmp, "regrets.json")

    def test_filter_key_normalise(self):
        self.assertEqual(regrets.filter_key("liquidité 12000$"), "liquidité")
        self.assertEqual(regrets.filter_key("âge 0.4 h"), "âge")
        self.assertEqual(regrets.filter_key("accélération volume 0.80x"), "accélération volume")
        self.assertEqual(regrets.filter_key("RugCheck danger : Mint Authority"), "sécurité RugCheck")
        self.assertEqual(regrets.filter_key("aller-retour Jupiter −14.0 %"), "taxe / honeypot")
        self.assertEqual(regrets.filter_key("vérification impossible (timeout)"), "vérification impossible")

    def test_simulate_exit_rules(self):
        c = dict(MC, stop_pct=20, tp_partiel_pct=40, tp_partiel_part=0.5, trailing_pct=20)
        self.assertLess(regrets.simulate(1.0, [0.7, 0.5, 0.4], c), -19)       # stop touché
        self.assertLess(regrets.simulate(1.0, [0.9, 0.0, None], c), -95)      # token disparu
        self.assertGreater(regrets.simulate(1.0, [2.0, 1.5, 1.2], c), 40)     # TP + trailing
        self.assertGreater(regrets.simulate(1.0, [1.5, 4.0, 10.0], c), 400)   # on laisse courir
        self.assertIsNone(regrets.simulate(1.0, [None, None, None], c))       # rien observé
        self.assertIsNone(regrets.simulate(0, [1.0], c))
        # un stop plus serré perd moins sur un token qui s'effondre
        serre = regrets.simulate(1.0, [0.5], dict(c, stop_pct=12))
        self.assertGreater(serre, regrets.simulate(1.0, [0.5], dict(c, stop_pct=30)))

    def test_observe_resolve_and_stats(self):
        reg = regrets.empty()
        met = {"liq": 50000, "age_h": 5, "accel": 2.0, "ratio": 1.5, "ch1": 10}
        self.assertTrue(regrets.observe(reg, "A", "AAA", 1.0, 0, "liquidité 12000$", met))
        self.assertFalse(regrets.observe(reg, "A", "AAA", 1.0, 0, "âge 0.2 h", met))  # un seul par token
        self.assertFalse(regrets.observe(reg, "B", "BBB", 0, 0, "liquidité 1$", met))  # prix inconnu
        regrets.observe(reg, "C", "CCC", 1.0, 0, "acheté", met, achete=True)
        self.assertEqual(len(reg["pending"]), 2)
        self.assertEqual(reg["pending"]["C"]["f"], "acheté")

        class Src:
            def __init__(self, px):
                self.px = px

            def dex_best_pairs(self, mints, prefer=None):
                return {m: {"priceUsd": str(self.px[m])} for m in mints if m in self.px}

        self.assertEqual(regrets.due(reg, 0), [])                      # rien dû avant 1 h
        regrets.resolve(reg, Src({"A": 1.5, "C": 1.5}), 3_600_000, MC)
        self.assertEqual(reg["pending"]["A"]["path"][0], 1.5)
        regrets.resolve(reg, Src({"A": 2.0, "C": 2.0}), 6 * 3_600_000, MC)
        self.assertEqual(len(reg["pending"]), 2)                       # pas encore clos
        regrets.resolve(reg, Src({"A": 3.0}), 24 * 3_600_000, MC)      # C a disparu -> prix 0
        self.assertEqual(reg["pending"], {})
        self.assertEqual(len(reg["replay"]), 2)
        s = {d["filtre"]: d for d in regrets.stats(reg, mise_usd=100)}
        self.assertGreater(s["liquidité"]["regret_usd"], 0)             # refus qui a coûté de l'argent
        self.assertEqual(s["liquidité"]["n"], 1)
        self.assertIn("acheté", s)

    def test_file_roundtrip_and_resume(self):
        reg = regrets.empty()
        regrets.observe(reg, "A", "AAA", 1.0, 0, "liquidité 1$", {"liq": 1})
        regrets.save(reg, self.path)
        again = regrets.load(self.path)
        self.assertEqual(list(again["pending"]), ["A"])
        self.assertEqual(regrets.load(os.path.join(self.tmp, "absent.json"))["pending"], {})
        r = regrets.resume(again, fresh())
        self.assertEqual(r["en_attente"], 1)
        self.assertEqual(r["observations"], 0)

    def test_pending_is_capped(self):
        reg = regrets.empty()
        for i in range(regrets.MAX_PENDING + 50):
            regrets.observe(reg, f"m{i}", "X", 1.0, 0, "liquidité 1$", {"liq": 1})
        self.assertEqual(len(reg["pending"]), regrets.MAX_PENDING)


class TestEvolution(unittest.TestCase):
    """🧬 Sélection naturelle des réglages sur les observations réelles."""

    def dataset(self, seed=0, n=240):
        """Piège caché que le réglage de départ ne voit pas : seuls les tokens très liquides montent."""
        rng = random.Random(seed)
        out = []
        for _ in range(n):
            liq = rng.choice([35000, 50000, 120000])
            up = liq >= 100000 and rng.random() < 0.8
            out.append({"px": 1.0, "path": [1.4, 2.0, 2.6] if up else [0.8, 0.4, 0.2],
                        "met": {"liq": liq, "age_h": 10, "accel": 2.0, "ratio": 1.5, "ch1": 10}})
        return out

    def test_genes_stay_in_bounds(self):
        rng = random.Random(0)
        g = {k: evolution.GENES[k][0] for k in evolution.GENES}
        for _ in range(200):
            g = evolution.mutate(g, rng, 2)
        for k, v in g.items():
            lo, hi, ent = evolution.GENES[k]
            self.assertGreaterEqual(v, lo)
            self.assertLessEqual(v, hi)
            if ent:
                self.assertIsInstance(v, int)

    def test_lazy_genome_is_not_rewarded(self):
        """Un génome qui n'achète presque rien n'est pas noté (sinon « ne rien faire » gagnerait)."""
        genes = dict(evolution.genome_depart(MC), liquidite_min_usd=150000)
        score, n = evolution.noter(genes, self.dataset(), MC)
        self.assertIsNone(score)
        self.assertLess(n, evolution.TRADES_MIN)

    def test_selection_finds_the_hidden_rule(self):
        data = self.dataset()
        evo = evolution.empty()
        for g in range(14):
            evolution.generation(evo, data, MC, seed=g)
        self.assertEqual(evo["generation"], 14)
        self.assertEqual(len(evo["pop"]), evolution.TAILLE)
        champ = evo["champion"]
        self.assertGreaterEqual(champ["trades"], evolution.TRADES_MIN)
        # il a appris à exiger plus de liquidité que le réglage de départ
        self.assertGreater(champ["genes"]["liquidite_min_usd"], MC["liquidite_min_usd"] * 1.3)
        # et il fait mieux que le génome de départ
        base, _ = evolution.noter(evolution.genome_depart(MC), data, MC)
        self.assertGreater(champ["score"], base)
        self.assertTrue(all(h["gen"] for h in evo["histoire"]))

    def test_proposals_format_and_bounds(self):
        evo = evolution.empty()
        evolution.generation(evo, self.dataset(), MC, seed=1)
        props = evolution.proposals(evo, CFG, maxi=2)
        self.assertTrue(props)
        for p in props:
            self.assertEqual(p["section"], "memecoins")
            self.assertIn((p["section"], p["parametre"]), brain.TUNABLE)
            self.assertEqual(p["source"], "évolution")
            self.assertNotEqual(p["avant"], p["valeur"])
        # un paramètre déjà en test n'est pas reproposé
        busy = {("memecoins", props[0]["parametre"])}
        self.assertTrue(all(p["parametre"] != props[0]["parametre"]
                            for p in evolution.proposals(evo, CFG, busy, maxi=3)))
        # le cerveau accepte ces propositions telles quelles
        self.assertTrue(brain.validate(props, CFG))

    def test_maybe_run_waits_for_data(self):
        tmp = os.path.join(tempfile.mkdtemp(), "evo.json")
        reg = {"replay": []}
        evo, ran = evolution.maybe_run(reg, CFG, 10**12, path=tmp)
        self.assertFalse(ran)
        reg = {"replay": self.dataset(n=evolution.OBS_MIN + 10)}
        evo, ran = evolution.maybe_run(reg, CFG, 10**12, path=tmp, seed=3)
        self.assertTrue(ran)
        self.assertEqual(evo["generation"], 1)
        again, ran2 = evolution.maybe_run(reg, CFG, 10**12 + 60_000, path=tmp)
        self.assertFalse(ran2)                                  # trop tôt pour une génération de plus
        self.assertEqual(again["generation"], 1)
        plus_tard = 10**12 + (evolution.INTERVALLE_H + 1) * 3_600_000
        _, ran3 = evolution.maybe_run(reg, CFG, plus_tard, path=tmp, seed=4)
        self.assertTrue(ran3)
        self.assertEqual(evolution.load(tmp)["generation"], 2)


class TestCerveauSansIA(unittest.TestCase):
    """Le cerveau doit continuer à apprendre quand l'IA de GitHub ne répond pas."""

    def summary(self, regret_usd=12.0, n=40):
        return {"marches": {"memecoins": {"trades": 20, "pnl_total": -4.2}},
                "memoire_des_regrets": {"en_attente": 300, "filtres": [
                    {"filtre": "liquidité", "n": n, "regret_usd": regret_usd, "mediane_pct": -5,
                     "moyenne_pct": 3, "part_gagnants": 0.3},
                    {"filtre": "âge", "n": n, "regret_usd": -6.0, "mediane_pct": -20,
                     "moyenne_pct": -12, "part_gagnants": 0.1}]}}

    def test_desserre_le_filtre_qui_coute(self):
        ch = brain.regret_changes(self.summary(), CFG, set())
        self.assertEqual(ch[0]["parametre"], "liquidite_min_usd")
        self.assertLess(ch[0]["valeur"], CFG["memecoins"]["liquidite_min_usd"])   # filtre élargi
        self.assertEqual(ch[0]["source"], "regrets")
        self.assertTrue(brain.validate(ch, CFG))

    def test_resserre_le_filtre_qui_protege(self):
        s = self.summary(regret_usd=-15.0)
        ch = brain.regret_changes(s, CFG, set())
        self.assertEqual(ch[0]["parametre"], "liquidite_min_usd")
        self.assertGreater(ch[0]["valeur"], CFG["memecoins"]["liquidite_min_usd"])  # filtre resserré

    def test_rien_sans_assez_de_donnees(self):
        self.assertEqual(brain.regret_changes(self.summary(n=3), CFG, set()), [])
        self.assertEqual([c["parametre"] for c in brain.regret_changes(self.summary(regret_usd=0.2), CFG, set())],
                         ["age_max_heures"])   # seul le filtre « âge » dépasse le seuil
        # un paramètre déjà en test n'est pas retouché
        self.assertNotIn("liquidite_min_usd",
                         [c["parametre"] for c in
                          brain.regret_changes(self.summary(), CFG, {("memecoins", "liquidite_min_usd")})])

    def test_cerveau_local_complet(self):
        evo = {"generation": 4, "champion": {"id": "G3-1", "score": 12.5, "trades": 40}}
        a = brain.local_brain(self.summary(), CFG, evo, {"journal": [], "experiences": []})
        self.assertIn("liquidité", a["analyse"])
        self.assertEqual(len(a["pensees"]), 3)
        self.assertTrue(a["theme"]["accent"].startswith("#"))
        self.assertTrue(brain.clean_theme(a["theme"], {}))
        # une espérance positive donne une humeur différente d'une négative
        s2 = {"marches": {"memecoins": {"trades": 20, "pnl_total": 8.0}}, "memoire_des_regrets": {}}
        self.assertNotEqual(brain.local_brain(s2, CFG, {}, {})["theme"]["humeur"],
                            a["theme"]["humeur"])


class TestSommeilEtReveil(unittest.TestCase):
    """Une stratégie perdante dort, puis réessaie toute seule à taille réduite."""

    def st_with(self, pnl, n=30):
        st = fresh()
        st["closed_trades"] = [{"market": "memecoins", "pnl": pnl, "cost": 10, "pnl_pct": pnl * 10,
                                "symbol": "X", "closed": "2026-12-01T10:00:00Z",
                                "opened": "2026-12-01T09:00:00Z", "reason_out": "stop"} for _ in range(n)]
        return st

    def test_mise_en_sommeil_pas_arret_definitif(self):
        st = self.st_with(-0.5)
        risk.judge_strategies(st, CFG)
        mk = st["markets"]["memecoins"]
        self.assertFalse(mk["enabled"])
        self.assertTrue(mk["sleep_until"])          # une date de réveil, pas un arrêt sec
        self.assertEqual(mk["sommeils"], 1)
        self.assertEqual(risk.wake_strategies(st, CFG), [])   # trop tôt

    def test_reveil_a_taille_reduite(self):
        st = self.st_with(-0.5)
        risk.judge_strategies(st, CFG)
        st["markets"]["memecoins"]["sleep_until"] = "2020-01-01T00:00:00Z"
        self.assertEqual(risk.wake_strategies(st, CFG), ["memecoins"])
        mk = st["markets"]["memecoins"]
        self.assertTrue(mk["enabled"])
        self.assertEqual(mk["prudence"], CFG["risque"]["reprise_taille"])
        self.assertIsNone(mk["disabled_reason"])
        # la taille de position est bien divisée
        st2 = self.st_with(-0.5)
        plein = risk.position_size(st2, CFG, "memecoins", 1.0, 0.8, {}, 0.9, 0.3)
        reduit = risk.position_size(st, CFG, "memecoins", 1.0, 0.8, {}, 0.9, 0.3)
        self.assertAlmostEqual(reduit, plein * CFG["risque"]["reprise_taille"], places=4)

    def test_ancienne_coupure_est_reveillee(self):
        """Les stratégies coupées par l'ancienne règle (sans date) repartent au prochain passage."""
        st = fresh()
        st["markets"]["memecoins"].update({"enabled": False, "disabled_reason": "espérance négative"})
        self.assertEqual(risk.wake_strategies(st, CFG), ["memecoins"])

    def test_prudence_levee_quand_ca_remarche(self):
        st = self.st_with(0.5)
        st["markets"]["memecoins"].update({"enabled": True, "prudence": 0.5})
        risk.judge_strategies(st, CFG)
        self.assertEqual(st["markets"]["memecoins"]["prudence"], 1.0)

    def test_sieste_raccourcie_si_la_config_change(self):
        st = self.st_with(-0.5)
        risk.judge_strategies(st, CFG)
        st["markets"]["memecoins"]["sleep_until"] = "2099-01-01T00:00:00Z"   # sieste trop longue
        risk.wake_strategies(st, CFG)
        self.assertLess(st["markets"]["memecoins"]["sleep_until"], "2098-01-01T00:00:00Z")

    def test_pas_rendormie_sur_ses_anciens_trades(self):
        """Le bug qui tuait le bot : réveillée puis rendormie aussitôt par les vieux trades."""
        st = self.st_with(-0.5)
        risk.judge_strategies(st, CFG)
        st["markets"]["memecoins"]["sleep_until"] = "2020-01-01T00:00:00Z"
        self.assertEqual(risk.wake_strategies(st, CFG), ["memecoins"])
        risk.judge_strategies(st, CFG)                     # dans le même passage
        self.assertTrue(st["markets"]["memecoins"]["enabled"], "elle doit rester réveillée")
        # et elle se rendort si ses NOUVEAUX trades sont mauvais
        for _ in range(CFG["risque"]["trades_min_avant_jugement"]):
            st["closed_trades"].append({"market": "memecoins", "pnl": -0.5, "cost": 10,
                                        "pnl_pct": -5, "symbol": "Y", "closed": "2099-01-01T00:00:00Z",
                                        "opened": "2099-01-01T00:00:00Z", "reason_out": "stop"})
        risk.judge_strategies(st, CFG)
        self.assertFalse(st["markets"]["memecoins"]["enabled"])


class TestTableauDeBord(unittest.TestCase):
    """La page se construit et contient bien les nouvelles sections."""

    def page(self):
        import time
        from bot import dashboard, regrets
        st = fresh()
        now = int(time.time())
        st["markets"]["memecoins"]["positions"]["Mint1111111111111111111111111111111111"] = {
            "symbol": "Mint1111111111111111111111111111111111", "name": "$TEST", "qty": 1000.0,
            "entry_price": 0.00004, "cost": 40.0, "fees": 0.4, "stop": 0.000032,
            "highest": 0.00006, "opened": "2026-12-06T10:00:00Z", "reason": "test",
            "tp_done": False, "realized": 0.0, "last_price": 0.000055,
            "hist": [[now - 600 + i * 60, 0.00004 * (1 + i / 40)] for i in range(10)]}
        st["markets"]["lancements"].update({"enabled": False, "sleep_until": "2099-01-01T00:00:00Z",
                                            "disabled_reason": "espérance négative"})
        for i in range(12):
            st["closed_trades"].append({
                "market": "memecoins", "symbol": f"T{i}", "qty": 10, "entry": 1.0,
                "exit": 1.2 if i % 2 else 0.8, "cost": 10.0, "proceeds": 12 if i % 2 else 8,
                "pnl": 2.0 if i % 2 else -2.0, "pnl_pct": 20.0 if i % 2 else -20.0, "fees": 0.1,
                "opened": f"2026-12-0{i % 5 + 1}T0{i % 9}:00:00Z",
                "closed": f"2026-12-0{i % 5 + 1}T1{i % 9}:00:00Z",
                "reason_in": "$T liquidité ok", "reason_out": "take profit partiel à +42 %" if i % 2 else "stop-loss touché",
                "hist": [[now - 500 + k * 60, 1.0 + k / 50] for k in range(8)]})
        st["equity_history"] = [{"t": f"2026-12-06T{h:02d}:00:00Z", "total": 1000 + h * 2,
                                 "btc": 42000 + h * 30} for h in range(10)]
        reg = regrets.empty()
        reg["pending"]["Mint2"] = {"m": "Mint2", "n": "$PRESQUE", "t": 0, "px": 1.0, "f": "liquidité",
                                   "d": "liquidité 27000$", "met": {"liq": 27000.0}, "path": [None, None, None]}
        regrets.save(reg)
        return dashboard.build(st, CFG, {}, True, "")

    def test_sections_presentes(self):
        p = self.page()
        for attendu in ("$TEST", "Positions ouvertes", "pchart", "Gains et pertes en R",
                        "Pourquoi il sort", "Par heure d", "Jour par jour",
                        "memebot-trades.csv", "Il a failli acheter", "$PRESQUE",
                        "Le bot contre le bitcoin", "data-look", "OBSIDIAN", "réveil dans"):
            self.assertIn(attendu, p, f"section manquante : {attendu}")
        # jamais de notation scientifique dans les blocs de prix (le journal archivé est à part)
        for bloc in re.findall(r'<div class="pf">.*?</div>', p) + re.findall(r'<div class="sgrid">.*?</div>', p):
            self.assertNotIn("e-0", bloc)
        self.assertEqual(p.count("<body"), 1)
        # les raisons de sortie sont regroupées, pas une par pourcentage
        self.assertEqual(p.count(">take profit partiel<"), 1)

    def test_courbe_et_prix(self):
        from bot.dashboard import price_chart, px
        self.assertIn("polyline", price_chart([[0, 1.0], [60, 1.2], [120, 1.1]], 1.0, 0.8, 1.4))
        self.assertIn("constitution", price_chart([], 1.0))      # pas assez de points
        self.assertEqual(px(0.00004212), "0.00004212")
        self.assertEqual(px(0), "0")
        self.assertEqual(px("x"), "—")


class TestPrixAberrants(unittest.TestCase):
    """Un prix faux de l'API ne doit plus fausser toutes les statistiques."""

    def test_pic_impossible_ignore(self):
        # cas réel observé : 0.0000431 -> 0.565 -> 0.0000606 (x13000 puis retour)
        self.assertEqual(regrets.clean_path(1.014e-05, [4.309e-05, 0.565, 6.065e-05]),
                         [4.309e-05, None, 6.065e-05])
        self.assertEqual(regrets.clean_path(1.0, [0.0, None, 2.0]), [0.0, None, 2.0])  # 0 = disparu

    def test_resultat_plafonne(self):
        r = regrets.simulate(1.014e-05, [4.309e-05, 0.565, 6.065e-05], MC)
        self.assertIsNotNone(r)
        self.assertLessEqual(r, regrets.MAX_GAIN)
        self.assertGreater(r, 100)                 # un vrai x4 reste un vrai gain
        self.assertGreaterEqual(regrets.simulate(1.0, [0.0], MC), -100.0)

    def test_regret_calcule_sur_la_mediane(self):
        """Un seul token qui fait x10 ne doit pas faire croire qu'un filtre coûte une fortune."""
        reg = regrets.empty()
        reg["agg"]["liquidité"] = {"n": 100, "somme": 900.0, "gains": 1000.0, "pertes": -100.0,
                                   "ech": [-20.0] * 99 + [1000.0]}
        d = regrets.stats(reg, mise_usd=10)[0]
        self.assertEqual(d["mediane_pct"], -20.0)
        self.assertLess(d["regret_usd"], 0)        # le filtre protège, malgré la somme positive

    def test_migration_automatique_des_anciens_fichiers(self):
        """Un fichier d'avant le correctif est recalculé tout seul au premier chargement."""
        import tempfile, os, json as _j
        chemin = os.path.join(tempfile.mkdtemp(), "r.json")
        vieux = {"pending": {}, "replay": [{"m": "a", "f": "liquidité", "px": 1.0,
                                            "path": [1.2, 1.3, 1.1], "met": {}}],
                 "agg": {"liquidité": {"n": 24493, "somme": 9.2e14, "gains": 9.2e14,
                                       "pertes": 0.0, "ech": [1e9]}}}
        with open(chemin, "w") as f:
            _j.dump(vieux, f)
        r = regrets.load(chemin)
        self.assertEqual(r["v"], regrets.VERSION)
        self.assertEqual(r["agg"]["liquidité"]["n"], 1)
        with open(chemin) as f:                      # et c'est bien écrit sur le disque
            self.assertEqual(_j.load(f)["v"], regrets.VERSION)

    def test_rebuild_efface_les_statistiques_faussees(self):
        reg = regrets.empty()
        reg["agg"]["liquidité"] = {"n": 9, "somme": 1e12, "gains": 1e12, "pertes": 0.0, "ech": [1e9]}
        reg["replay"] = [{"m": "a", "f": "liquidité", "px": 1.0, "path": [1.2, 1.3, 1.1], "met": {}}]
        regrets.rebuild(reg, MC)
        self.assertEqual(reg["agg"]["liquidité"]["n"], 1)
        self.assertLess(abs(reg["agg"]["liquidité"]["somme"]), 100)


class TestEchantillonnage(unittest.TestCase):
    """On ne retient que les tokens qui ont failli passer : les autres n'apprennent rien."""

    def test_ecart_au_seuil(self):
        from bot.strategies.memecoins import rejection_gap
        c = CFG["memecoins"]
        proche = rejection_gap(c, {"liq": c["liquidite_min_usd"] * 0.9}, "liquidité 27000$")
        loin = rejection_gap(c, {"liq": 0.0}, "liquidité 0$")
        self.assertAlmostEqual(proche, 0.1, places=2)
        self.assertAlmostEqual(loin, 1.0, places=2)
        self.assertLess(proche, loin)
        # un token trop jeune est loin, un token un peu trop vieux est proche
        self.assertGreater(rejection_gap(c, {"age_h": 0.02}, "âge 0.0 h"), 0.9)
        self.assertLess(rejection_gap(c, {"age_h": c["age_max_heures"] * 1.1}, "âge 80 h"), 0.2)
        self.assertEqual(rejection_gap(c, {}, "âge 5 h"), 1.0)          # mesure absente

    def test_note_tiree_par_le_critere_le_plus_faible(self):
        from bot.strategies.memecoins import token_score
        c = CFG["memecoins"]
        parfait = {"liq": c["liquidite_min_usd"] * 2, "v1": c["volume_h1_min_usd"] * 2,
                   "accel": c["acceleration_volume_min"] * 2, "ratio": c["ratio_achats_ventes_min"] * 2,
                   "age_h": c["age_min_heures"] + 1, "ch1": 5}
        self.assertGreater(token_score(c, parfait), 90)
        sans_liquidite = dict(parfait, liq=0.0)
        self.assertLess(token_score(c, sans_liquidite), 45)      # une seule case vide suffit
        self.assertLess(token_score(c, sans_liquidite), token_score(c, parfait))

    def test_evolution_peut_regler_l_age_minimum(self):
        self.assertIn(("memecoins", "age_min_heures"), brain.TUNABLE)
        self.assertIn("age_min_heures", evolution.GENES)
        genes = dict(evolution.genome_depart(MC), age_min_heures=0.01)
        self.assertTrue(evolution.achete(genes, {"liq": 99e3, "age_h": 0.02, "accel": 3.0,
                                                 "ratio": 2.0, "ch1": 5}))


class TestLaboratoire(unittest.TestCase):
    """Rejouer les vrais trades avec d'autres sorties — sans se mentir."""

    def trade(self, prix, **kw):
        t = {"market": "memecoins", "entry": prix[0], "cost": 100.0, "fees": 0.5,
             "pnl_pct": (prix[-1] / prix[0] - 1) * 100, "reason_out": "stop-loss touché",
             "hist": [[i * 60, p] for i, p in enumerate(prix)]}
        t.update(kw)
        return t

    def test_stop_touche(self):
        r = labo.rejoue(self.trade([1.0, 0.95, 0.7, 0.6]), stop_pct=20, tp_pct=40, trail_pct=20)
        self.assertLess(r, -19)
        self.assertGreater(r, -25)

    def test_tp_puis_trailing(self):
        r = labo.rejoue(self.trade([1.0, 1.5, 2.0, 1.4]), stop_pct=20, tp_pct=40, trail_pct=20)
        self.assertGreater(r, 30)

    def test_stop_plus_large_change_le_resultat(self):
        prix = [1.0, 0.82, 1.4, 1.6]          # il plonge puis remonte
        serre = labo.rejoue(self.trade(prix), stop_pct=12, tp_pct=40, trail_pct=20)
        large = labo.rejoue(self.trade(prix), stop_pct=40, tp_pct=40, trail_pct=20)
        self.assertLess(serre, large)          # le stop serré sort avant la remontée

    def test_jeton_mort_part_a_moitie_prix(self):
        """Si le jeton a cessé d'être échangé, aucun réglage ne sauve la position."""
        prix = [1.0, 1.1, 1.2]
        vivant = labo.rejoue(self.trade(prix), stop_pct=20, tp_pct=90, trail_pct=20)
        mort = labo.rejoue(self.trade(prix, reason_out="plus aucun échange : sortie à moitié prix"),
                           stop_pct=20, tp_pct=90, trail_pct=20)
        self.assertGreater(vivant, mort)
        self.assertLess(mort, 0)

    def test_creux_entre_deux_releves(self):
        """Un stop serré ne doit pas paraître meilleur juste parce qu'on ne voit pas les mèches."""
        self.assertGreater(labo.creux([1.0, 1.2, 0.9, 1.1]), 0)
        self.assertEqual(labo.creux([1.0]), 0.0)

    def test_grille_et_controle(self):
        trades = [self.trade([1.0, 1.0 + (i % 5) / 10, 0.9 + (i % 3) / 10]) for i in range(12)]
        g = labo.grille(trades, "memecoins", {"stop": 20, "tp": 40, "trail": 20})
        self.assertEqual(g["trades"], 12)
        self.assertTrue(g["combinaisons"])
        # les réglages actuels figurent toujours dans la grille, pour pouvoir comparer
        self.assertTrue(any(d["stop"] == 20 and d["tp"] == 40 and d["trail"] == 20
                            for d in g["combinaisons"]))
        self.assertEqual(g["combinaisons"], sorted(g["combinaisons"], key=lambda d: -d["moyenne"]))

    def test_pas_assez_de_trades_pour_agir(self):
        st = fresh()
        st["closed_trades"] = [self.trade([1.0, 1.2, 0.8]) for _ in range(10)]
        rap = labo.analyse(st, CFG)
        g = rap["marches"]["memecoins"]
        self.assertTrue(g["combinaisons"])                      # on affiche
        self.assertEqual(labo.propositions(rap, CFG), [])       # mais on ne touche à rien
        st["closed_trades"] = [self.trade([1.0, 1.2, 0.8]) for _ in range(labo.MIN_POUR_AGIR + 5)]
        rap2 = labo.analyse(st, CFG)
        for p in labo.propositions(rap2, CFG, maxi=3):
            self.assertIn((p["section"], p["parametre"]), brain.TUNABLE)
            self.assertEqual(p["source"], "laboratoire")
        self.assertIsNotNone(rap2["marches"]["memecoins"]["ecart_controle"])


class TestPrixFiables(unittest.TestCase):
    """Le prix d'une position ne doit jamais sauter à cause de la source, seulement du marché."""

    def test_pool_d_achat_conserve(self):
        """Un jeton vit sur plusieurs pools à des prix différents : on garde celui de l'achat."""
        from bot import sources
        appels = {}

        def faux_get(url):
            appels["url"] = url
            return [{"baseToken": {"address": "M"}, "pairAddress": "pool-A",
                     "liquidity": {"usd": 10_000}, "priceUsd": "1.0"},
                    {"baseToken": {"address": "M"}, "pairAddress": "pool-B",
                     "liquidity": {"usd": 90_000}, "priceUsd": "60.0"}]
        vrai, sources.get_json = sources.get_json, faux_get
        try:
            sans = sources.dex_best_pairs(["M"])
            avec = sources.dex_best_pairs(["M"], {"M": "pool-A"})
        finally:
            sources.get_json = vrai
        self.assertEqual(sans["M"]["pairAddress"], "pool-B")      # sans consigne : le plus liquide
        self.assertEqual(avec["M"]["pairAddress"], "pool-A")      # avec : celui de l'achat
        self.assertEqual(avec["M"]["priceUsd"], "1.0")

    def test_bond_de_prix_ignore_un_passage(self):
        """Un prix divisé par 60 en un passage n'est pas un marché : on ne vend pas dessus."""
        from bot.strategies import memecoins
        st = fresh()
        mk = st["markets"]["memecoins"]
        mk["positions"]["M"] = {"symbol": "M", "name": "$M", "qty": 1000.0, "entry_price": 1.0,
                                "cost": 40.0, "fees": 0.4, "stop": 0.8, "initial_stop": 0.8,
                                "highest": 1.0, "opened": "2026-12-28T10:00:00Z", "opened_ms": 0,
                                "reason": "test", "tp_done": False, "realized": 0.0,
                                "last_price": 1.0, "entry_liquidity": 50_000, "pool": "pool-A"}

        class Src:
            def __init__(self, px):
                self.px = px

            def dex_best_pairs(self, mints, prefer=None):
                return {"M": {"priceUsd": str(self.px), "liquidity": {"usd": 50_000},
                              "txns": {"m5": {"buys": 5, "sells": 5}}}}

        def passe(px):
            memecoins.run({"st": st, "cfg": CFG, "broker": PaperBroker(st), "prices": {},
                           "src": Src(px), "buys_allowed": False, "scan": False, "now_ms": 10**6})

        passe(0.016)                                   # divisé par 60 : suspect
        self.assertIn("M", mk["positions"], "il ne doit pas vendre sur un prix aberrant")
        self.assertTrue(any("suspect" in l for l in st["log"]))
        passe(0.016)                                   # confirmé au passage suivant : on sort
        self.assertNotIn("M", mk["positions"])

    def test_vraie_baisse_declenche_bien_le_stop(self):
        """Le garde-fou ne doit pas empêcher un stop normal de fonctionner."""
        from bot.strategies import memecoins
        st = fresh()
        mk = st["markets"]["memecoins"]
        mk["positions"]["M"] = {"symbol": "M", "name": "$M", "qty": 1000.0, "entry_price": 1.0,
                                "cost": 40.0, "fees": 0.4, "stop": 0.8, "initial_stop": 0.8,
                                "highest": 1.0, "opened": "2026-12-28T10:00:00Z", "opened_ms": 0,
                                "reason": "test", "tp_done": False, "realized": 0.0,
                                "last_price": 1.0, "entry_liquidity": 50_000, "pool": "pool-A"}

        class Src:
            def dex_best_pairs(self, mints, prefer=None):
                return {"M": {"priceUsd": "0.78", "liquidity": {"usd": 50_000},
                              "txns": {"m5": {"buys": 5, "sells": 5}}}}

        memecoins.run({"st": st, "cfg": CFG, "broker": PaperBroker(st), "prices": {},
                       "src": Src(), "buys_allowed": False, "scan": False, "now_ms": 10**6})
        self.assertNotIn("M", mk["positions"])
        self.assertIn("stop-loss", st["closed_trades"][-1]["reason_out"])
        self.assertGreater(st["closed_trades"][-1]["pnl_pct"], -25)   # proche du stop réglé


class TestAvantage(unittest.TestCase):
    """Le bot doit dire franchement s'il ne bat pas des stratégies sans effort."""

    def st_with(self, pnl_pct, n=25, btc=(42000, 46000), total=(1000, 980)):
        st = fresh()
        st["closed_trades"] = [{"market": "memecoins", "pnl": pnl_pct / 10, "pnl_pct": pnl_pct,
                                "cost": 10, "symbol": "X", "closed": "2026-12-20T10:00:00Z"}
                               for _ in range(n)]
        st["equity_history"] = [{"t": "2026-12-06T00:00:00Z", "total": total[0], "btc": btc[0]},
                                {"t": "2026-12-15T00:00:00Z", "total": (total[0] + total[1]) / 2,
                                 "btc": (btc[0] + btc[1]) / 2},
                                {"t": "2026-12-28T00:00:00Z", "total": total[1], "btc": btc[1]}]
        return st

    def reg(self, median_pct, n=30):
        return {"agg": {"liquidité": {"n": n, "ech": [median_pct] * n}}}

    def test_aucune_reference_battue_est_dit_franchement(self):
        a = avantage.mesure(self.st_with(-20.0), self.reg(-5.0))
        self.assertEqual(a["battues"], 0)
        self.assertIn("ne bat aucune", a["conclusion"])
        self.assertIn("ne rien faire", [v["contre"] for v in a["verdicts"]])

    def test_les_trois_battues(self):
        a = avantage.mesure(self.st_with(10.0, btc=(42000, 41000), total=(1000, 1100)),
                            self.reg(-30.0))
        self.assertEqual(a["battues"], 3)
        self.assertIn("confirmer", a["conclusion"])

    def test_pas_assez_de_trades_pour_conclure(self):
        a = avantage.mesure(self.st_with(10.0, n=5), self.reg(-30.0, n=5))
        self.assertIn("pas encore assez", a["conclusion"].lower())
        self.assertNotIn("le hasard parmi les jetons vus", [v["contre"] for v in a["verdicts"]])

    def test_mediane_et_moyenne_toutes_deux_rapportees(self):
        st = self.st_with(-20.0)
        st["closed_trades"][0]["pnl_pct"] = 900.0        # un seul énorme gagnant
        a = avantage.mesure(st, self.reg(-5.0))
        self.assertGreater(a["bot"]["moyenne"], 0)        # la moyenne devient positive
        self.assertLess(a["bot"]["mediane"], 0)           # la médiane reste négative
        self.assertEqual(a["battues"], 0)                 # et c'est la médiane qui tranche


class TestCapitalDormant(unittest.TestCase):
    """Les 150 $ qui dorment en crypto doivent être justifiés par des chiffres."""

    def test_journal_du_filtre_chiffre_son_cout(self):
        from bot.dashboard import regime_view
        st = fresh()
        st["markets"]["crypto"]["cash"] = 150.0
        # filtre fermé pendant que le bitcoin monte de 10 % : rester en liquide a coûté
        st["regime_journal"] = {f"2026-12-{10 + i:02d}": {"ouvert": False, "btc": 40000 * (1.02 ** i)}
                                for i in range(6)}
        html = regime_view(st)
        self.assertIn("coûté", html)
        self.assertIn("jours sur", html)
        # filtre fermé pendant que le bitcoin s'effondre : il a protégé
        st["regime_journal"] = {f"2026-12-{10 + i:02d}": {"ouvert": False, "btc": 40000 * (0.95 ** i)}
                                for i in range(6)}
        self.assertIn("évité", regime_view(st))

    def test_rien_tant_qu_il_n_y_a_pas_assez_de_jours(self):
        from bot.dashboard import regime_view
        st = fresh()
        st["regime_journal"] = {"2026-12-10": {"ouvert": False, "btc": 40000}}
        self.assertEqual(regime_view(st), "")


if __name__ == "__main__":
    unittest.main()


class TestOptimizeConfigEdit(unittest.TestCase):
    def test_set_value_keeps_comments(self):
        from bot.optimize import set_value
        text = open("config.yaml", encoding="utf-8").read()
        new = set_value(text, "crypto", "stop_atr", 3.0)
        new = set_value(new, "actions", "momentum_periodes_jours", "[126, 252]")
        cfg = yaml.safe_load(new)
        self.assertEqual(cfg["crypto"]["stop_atr"], 3.0)
        self.assertEqual(cfg["actions"]["momentum_periodes_jours"], [126, 252])
        self.assertEqual(cfg["actions"]["stop_atr"] if "stop_atr" in cfg["actions"] else None, None)
        self.assertIn("# jours de bourse", new)
        self.assertEqual(len(new.split("\n")), len(text.split("\n")))


class FakeTG:
    enabled = True
    chat = "42"

    def __init__(self, ups):
        self.ups, self.sent = ups, []

    def send(self, t):
        self.sent.append(t)

    def photo(self, png, cap=""):
        self.sent.append(cap)

    def album(self, pngs, cap=""):
        self.sent.append(cap)

    def updates(self, off):
        u, self.ups = self.ups, []
        return u

    def set_commands(self):
        return {"ok": True}


class TestTelegramCommands(unittest.TestCase):
    def test_only_owner_can_pause(self):
        from bot import tgbot
        st = fresh()
        tg = FakeTG([{"update_id": 1, "message": {"chat": {"id": 7}, "text": "/pause"}}])
        tgbot.handle_commands(tg, st, CFG, {})
        self.assertFalse(st.get("manual_pause"))
        tg = FakeTG([{"update_id": 2, "message": {"chat": {"id": 42}, "text": "/pause"}}])
        tgbot.handle_commands(tg, st, CFG, {})
        self.assertTrue(st["manual_pause"])
        ok, why = risk.update_periods(st, CFG, {})
        self.assertFalse(ok)
        tg = FakeTG([{"update_id": 3, "message": {"chat": {"id": 42}, "text": "/reprendre"}}])
        tgbot.handle_commands(tg, st, CFG, {})
        self.assertFalse(st["manual_pause"])
        self.assertEqual(st["tg_offset"], 4)


class TestTsmomAndShadow(unittest.TestCase):
    def test_tsmom_mode_runs_and_trades(self):
        import copy
        cfg = copy.deepcopy(CFG)
        cfg["crypto"]["mode"] = "tsmom"
        cfg["actions"]["actif"] = False
        cfg["memecoins"]["actif"] = False
        fm = FakeMarket(5)
        st = state.new_state(cfg)
        from datetime import timedelta, timezone as tz
        t0 = datetime(2026, 1, 1, tzinfo=tz.utc)
        for step in range(800):
            fm.step = step * 6  # ~1,5 jour de bougies 4h... avance vite dans le temps
            fm.now_ms = 10_000_000_000 + step * 900_000
            state.CLOCK = t0 + timedelta(hours=6 * step)
            st, prices, _, _ = run_once(cfg, st, src=fm, ctx_extra={"now_ms": fm.now_ms})
            self.assertGreaterEqual(st["markets"]["crypto"]["cash"], -1e-6)
            self.assertLessEqual(len(st["markets"]["crypto"]["positions"]), cfg["crypto"]["positions_max"])
        state.CLOCK = None
        trades = [t for t in st["closed_trades"] if t["market"] == "crypto"]
        print(f"tsmom: {len(trades)} trades crypto")
        self.assertTrue(len(trades) > 0)

    def test_shadow_tracking(self):
        from bot.strategies import memecoins as mc
        st = fresh()
        mc.shadow_add(st, "A", "AAA", 1.0, 0, "acheté")
        mc.shadow_add(st, "B", "BBB", 1.0, 0, "refusé (sécurité RugCheck)")
        mc.shadow_add(st, "A", "AAA", 1.0, 0, "acheté")  # doublon ignoré

        class Src:
            def dex_best_pairs(self, mints, prefer=None):
                return {"A": {"priceUsd": "1.3"}}  # B a disparu
        mc.shadow_resolve(st, Src(), 25 * 3_600_000)
        groups, pending = mc.shadow_stats(st)
        g = {x["decision"]: x for x in groups}
        self.assertEqual(pending, 0)
        self.assertAlmostEqual(g["acheté"]["mediane"], 0.3, places=6)
        self.assertEqual(g["refusé (sécurité RugCheck)"]["effondres"], 1.0)


class TestCopyWallets(unittest.TestCase):
    def _src(self, trades):
        class Src:
            def gecko_trades(self, pool):
                return trades[pool]
        return Src()

    def test_learn_and_signal(self):
        from bot.strategies import wallets
        from bot import funnel
        cfg = yaml.safe_load(open("config.yaml", encoding="utf-8"))
        st = fresh()
        now_ms = 1_800_000_000_000
        def pair(mint, pool):
            return {"pairAddress": pool, "baseToken": {"address": mint, "symbol": mint},
                    "priceChange": {"h24": 80}, "liquidity": {"usd": 90000}, "volume": {"h24": 500000, "h1": 50000}}
        # deux tokens gagnants : W1 et W2 y gagnent de l'argent, BOT trade trop souvent
        win = lambda w: [{"wallet": w, "kind": "buy", "usd": 300, "ts": 1}, {"wallet": w, "kind": "sell", "usd": 900, "ts": 2}]
        bot_tr = [{"wallet": "BOT", "kind": "buy", "usd": 500, "ts": i} for i in range(50)] + [{"wallet": "BOT", "kind": "sell", "usd": 2000, "ts": 99}]
        trades = {"P1": win("W1") + win("W2") + bot_tr, "P2": win("W1") + win("W2")}
        src = self._src(trades)
        cand = {"T1": pair("T1", "P1"), "T2": pair("T2", "P2")}
        wallets.learn(st, cfg, src, cand, now_ms)
        self.assertEqual(set(wallets.smart_set(st, wallets._cfg(cfg))), {"W1", "W2"})  # BOT écarté
        # signal : W1 et W2 viennent d'acheter T3
        recent = [{"wallet": w, "kind": "buy", "usd": 400, "ts": now_ms / 1000 - 300} for w in ("W1", "W2")]
        src2 = self._src({"P3": recent})
        sig = wallets.signals(st, cfg, src2, {"T3": pair("T3", "P3")}, set(), now_ms)
        self.assertEqual(sig, {"T3": 2})
        self.assertEqual(funnel.snapshot(st)["copy_signals"], 1)
        # un seul smart wallet : pas de signal
        one = [{"wallet": "W1", "kind": "buy", "usd": 400, "ts": now_ms / 1000 - 300}]
        self.assertEqual(wallets.signals(st, cfg, self._src({"P3": one}), {"T3": pair("T3", "P3")}, set(), now_ms), {})

    def test_dashboard_renders_with_funnel(self):
        from bot import dashboard, funnel
        st = fresh()
        funnel.count(st, "scout", 40)
        funnel.feed(st, "analyst", "TEST refusé <b>")
        html = dashboard.build(st, CFG, {}, True, "")
        self.assertIn("Copy funnel", html)
        self.assertIn("40 tokens", html)
        self.assertNotIn("<b>TEST", html)  # échappé


class TestLiveMode(unittest.TestCase):
    def setUp(self):
        import os
        from bot import live
        self.live, self.calls = live, []
        self.cfg = yaml.safe_load(open("config.yaml", encoding="utf-8"))
        for k in ("LIVE_CONFIRM", "SOLANA_PRIVATE_KEY"):
            os.environ.pop(k, None)
        live.swap = lambda c, i, o, a: self.calls.append((i, o, a)) or "SIG"
        live.sol_price_usd = lambda: 100.0
        live.owner_address = lambda: "OWNER"
        live.token_balance_raw = lambda c, o, m: 1000

    def ev(self, kind, mint="MINT", **kw):
        return dict({"kind": kind, "market": "memecoins", "symbol": mint, "name": "TOK"}, **kw)

    def test_off_by_default_and_needs_every_switch(self):
        import os
        st = fresh()
        self.live.process(st, self.cfg, [self.ev("ACHAT")])
        self.assertEqual(self.calls, [])  # live.actif = false
        cfg = dict(self.cfg, live={"actif": True, "dry_run": False})
        self.live.process(st, cfg, [self.ev("ACHAT")])
        self.assertEqual(self.calls, [])  # pas de secrets -> pas armé
        os.environ["LIVE_CONFIRM"], os.environ["SOLANA_PRIVATE_KEY"] = "OUI", "x"
        cfg = dict(self.cfg, live={"actif": True, "dry_run": True})
        self.live.process(st, cfg, [self.ev("ACHAT")])
        self.assertEqual(self.calls, [])  # dry_run -> aucun ordre
        os.environ.pop("LIVE_CONFIRM")

    def test_real_orders_cap_and_sell(self):
        import os
        os.environ["LIVE_CONFIRM"], os.environ["SOLANA_PRIVATE_KEY"] = "OUI", "x"
        st = fresh()
        cfg = dict(self.cfg, live={"actif": True, "dry_run": False, "plafond_total_usd": 12, "mise_usd": 5})
        for m in ("A", "B", "C", "D"):
            self.live.process(st, cfg, [self.ev("ACHAT", m)])
        buys = [c for c in self.calls if c[0] == self.live.SOL]
        self.assertEqual(len(buys), 3)  # 5 + 5 + 2 = 12 $ ; le 4e dépasse le plafond
        self.assertLessEqual(self.live.engaged(st), 12.0001)
        self.live.process(st, cfg, [self.ev("VENTE", "A", partial=True, fraction=0.5)])
        self.assertEqual(self.calls[-1], ("A", self.live.SOL, 500))  # moitié du solde on-chain
        self.live.process(st, cfg, [self.ev("VENTE", "A", fraction=1.0)])
        self.assertNotIn("A", st["live"]["engaged"])
        os.environ.pop("LIVE_CONFIRM"); os.environ.pop("SOLANA_PRIVATE_KEY")

    def test_no_buy_when_paused_but_sell_allowed(self):
        import os
        os.environ["LIVE_CONFIRM"], os.environ["SOLANA_PRIVATE_KEY"] = "OUI", "x"
        st = fresh()
        cfg = dict(self.cfg, live={"actif": True, "dry_run": False})
        st["paused"] = True
        self.live.process(st, cfg, [self.ev("ACHAT", "A")])
        self.assertEqual(self.calls, [])
        st["paused"] = False
        self.live.process(st, cfg, [self.ev("ACHAT", "A")])
        st["paused"] = True
        self.live.process(st, cfg, [self.ev("VENTE", "A", fraction=1.0)])
        self.assertEqual(self.calls[-1][1], self.live.SOL)  # la vente passe même en pause
        os.environ.pop("LIVE_CONFIRM"); os.environ.pop("SOLANA_PRIVATE_KEY")


class TestPumpStream(unittest.TestCase):
    def test_stream_signal(self):
        from bot.strategies import wallets
        cfg = yaml.safe_load(open("config.yaml", encoding="utf-8"))
        st = fresh()
        st["wallets"] = {"W1": {"wins": 2, "profit": 500, "tokens": []}, "W2": {"wins": 3, "profit": 900, "tokens": []}}
        now_ms = 1_800_000_000_000

        class Src:
            def pumpportal_trades(self, ws, seconds):
                return [{"wallet": "W1", "mint": "M1", "kind": "buy", "sol": 1.0},
                        {"wallet": "W2", "mint": "M1", "kind": "buy", "sol": 2.0},
                        {"wallet": "W1", "mint": "M2", "kind": "sell", "sol": 1.0},
                        {"wallet": "XX", "mint": "M3", "kind": "buy", "sol": 1.0}]
        wallets.listen(st, cfg, Src(), now_ms)
        self.assertEqual(set(st["wallet_buys"]), {"M1"})  # ni vente, ni inconnu
        self.assertEqual(len(st["wallet_buys"]["M1"]), 2)
        cand = {"M1": {"pairAddress": "P", "baseToken": {"symbol": "TOK"}, "liquidity": {"usd": 80000}, "volume": {"h1": 1}}}
        sig = wallets.signals(st, cfg, Src(), cand, set(), now_ms)
        self.assertEqual(sig, {"M1": 2})
        wallets.listen(st, cfg, type("S", (), {})(), now_ms + 3 * 3600 * 1000)  # fenêtre expirée
        self.assertEqual(st["wallet_buys"], {})


class TestClimate(unittest.TestCase):
    def test_climate_reduces_size_in_bad_conditions(self):
        from bot import regime

        class Src:
            def fear_greed(self):
                return 12
            def kraken_ohlc(self, pair, interval):
                return [{"c": 100 - i * 0.5} for i in range(60)]  # SOL en baisse
        st = fresh()
        c = regime.climate(st, Src(), force=True)
        self.assertAlmostEqual(c["mult"], 0.42, places=2)  # 0.6 x 0.7
        self.assertEqual(c["label"], "défensif")

        class Good:
            def fear_greed(self):
                return 55
            def kraken_ohlc(self, pair, interval):
                return [{"c": 100 + i} for i in range(60)]
        self.assertEqual(regime.climate(fresh(), Good(), force=True)["mult"], 1.0)
        self.assertEqual(regime.climate(fresh(), object(), force=True)["mult"], 1.0)  # sources HS : jamais bloquant


class GoldSrc:
    """Or synthétique : tendance haussière, pullback sur l'EMA21 puis bougie de reprise."""

    def __init__(self):
        self.price = None
        import math as _m
        self.m15 = []
        p = 3000.0
        for i in range(700):
            p += 0.8 + 3 * _m.sin(i / 4)
            self.m15.append(dict(t=i * 900, o=p - 1, h=p + 2, l=p - 3, c=p, v=100))
        for k in range(4):  # pullback qui touche l'EMA21
            p -= 1.5
            self.m15.append(dict(t=(700 + k) * 900, o=p + 1.5, h=p + 2, l=p - 10, c=p, v=100))
        last = self.m15[-1]
        self.m15.append(dict(t=704 * 900, o=last["c"], h=last["c"] + 6.5, l=last["c"] - 1, c=last["c"] + 6, v=100))

    @staticmethod
    def _trend(n, step_s, slope):
        out, p = [], 2500.0
        for i in range(n):
            p += slope + (3 if i % 2 else -2)
            out.append(dict(t=i * step_s, o=p - 1, h=p + 4, l=p - 4, c=p, v=100))
        return out

    def kraken_ohlc(self, pair, interval):
        if interval == 15:
            return self.m15, self.price or self.m15[-1]["c"]
        if interval == 60:
            return self._trend(720, 3600, 1.5), self.m15[-1]["c"]
        if interval == 240:
            return self._trend(720, 14400, 3.0), self.m15[-1]["c"]
        return self._trend(60, 86400, 5.0), self.m15[-1]["c"]


class TestGold(unittest.TestCase):
    def setUp(self):
        import copy
        from datetime import timezone
        self.cfg = copy.deepcopy(CFG)
        state.CLOCK = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)  # mardi 10h GMT

    def tearDown(self):
        state.CLOCK = None

    def test_pullback_buy_partial_and_break_even(self):
        from bot.strategies import gold
        self.cfg["or"]["score_min"] = 0  # on teste la mécanique, pas le score
        src, st = GoldSrc(), state.new_state(self.cfg)
        broker = PaperBroker(st)
        ctx = {"st": st, "cfg": self.cfg, "broker": broker, "prices": {}, "src": src, "buys_allowed": True}
        gold.run(ctx)
        pos = st["markets"]["or"]["positions"].get("XAU")
        self.assertIsNotNone(pos, "le pullback aurait dû déclencher un achat")
        self.assertLess(pos["stop"], pos["entry_price"])
        r = pos["r"]
        self.assertGreater(r, 0)
        self.assertAlmostEqual(pos["target"], pos["entry_price"] + 3 * r)
        # +1R : moitié vendue, stop à l'entrée
        src.price = pos["entry_price"] + 1.05 * r
        gold.run(ctx)
        pos = st["markets"]["or"]["positions"]["XAU"]
        self.assertTrue(pos["tp_done"])
        self.assertGreater(pos["stop"], pos["entry_price"])
        self.assertTrue(st["closed_trades"][-1]["partial"])
        # retour au point d'entrée : sortie sans perte sur le reste
        src.price = pos["entry_price"]
        gold.run(ctx)
        self.assertNotIn("XAU", st["markets"]["or"]["positions"])
        self.assertGreater(sum(t["pnl"] for t in st["closed_trades"]), 0)
        self.assertGreaterEqual(st["markets"]["or"]["cash"], 0)

    def test_no_buy_outside_session(self):
        from datetime import timezone
        from bot.strategies import gold
        self.cfg["or"]["score_min"] = 0
        state.CLOCK = datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc)  # samedi
        st = state.new_state(self.cfg)
        gold.run({"st": st, "cfg": self.cfg, "broker": PaperBroker(st), "prices": {}, "src": GoldSrc(),
                  "buys_allowed": True})
        self.assertEqual(st["markets"]["or"]["positions"], {})

    def test_existing_portfolio_gets_gold_without_creating_money(self):
        st = state.new_state(self.cfg)
        del st["markets"]["or"]
        st["markets"]["crypto"].update(cash=400.0, start_capital=400.0)
        before = sum(m["cash"] for m in st["markets"].values())
        state.ensure_markets(st, self.cfg)
        self.assertIn("or", st["markets"])
        self.assertAlmostEqual(st["markets"]["or"]["cash"], 150.0)
        self.assertAlmostEqual(st["markets"]["crypto"]["cash"], 250.0)
        self.assertAlmostEqual(sum(m["cash"] for m in st["markets"].values()), before)

    def test_indicators_adx_macd(self):
        from bot.indicators import adx, macd_hist
        up = [100 + i for i in range(80)]
        a, dp, dm = adx([x + 1 for x in up], [x - 1 for x in up], up, 14)
        self.assertGreater(a[-1], 50)
        self.assertGreater(dp[-1], dm[-1])
        self.assertIsNotNone(macd_hist(up)[-1])


class LaunchSrc:
    def __init__(self):
        self.new, self.trades = [], {}

    def kraken_ohlc(self, pair, interval):
        return [], 200.0  # SOL à 200 $

    def pumpportal_launches(self, watch, seconds):
        out = {"new": self.new, "trades": self.trades}
        self.new = []
        return out

    def dex_best_pairs(self, mints, prefer=None):
        """Même source que les sorties : prix en dollars, SOL à 200 $."""
        return {m: {"priceUsd": str(t["price_sol"] * 200), "pairAddress": f"pool-{m}",
                    "txns": {"m5": {"buys": t.get("n", 2), "sells": 0}}}
                for m, t in self.trades.items() if m in mints and t.get("price_sol")}


import copy as _copy

CFG_IMMEDIAT = _copy.deepcopy(CFG)
CFG_IMMEDIAT["lancements"]["attente_minutes"] = 0      # pour tester les sorties sans la salle d'attente


class TestLaunches(unittest.TestCase):
    def ctx(self, st, src, now, cfg=None):
        return {"st": st, "cfg": cfg or CFG_IMMEDIAT, "broker": PaperBroker(st), "prices": {}, "src": src,
                "buys_allowed": True, "now_s": now}

    def test_salle_d_attente(self):
        """Un lancement n'est acheté que s'il vit encore après le délai d'attente."""
        from bot.strategies import launches
        st, src = fresh(), LaunchSrc()
        src.new = [{"mint": "VIVANT", "name": "v", "symbol": "VIV", "price_sol": 1e-7, "mcap_sol": 30, "dev_sol": 1},
                   {"mint": "MORT", "name": "m", "symbol": "MOR", "price_sol": 1e-7, "mcap_sol": 30, "dev_sol": 1}]
        src.trades = {}
        launches.run(self.ctx(st, src, 1000, CFG))
        mk = st["markets"]["lancements"]
        self.assertEqual(list(mk["positions"]), [])                     # personne n'est acheté tout de suite
        self.assertEqual(sorted(st["last_eval"]["lancements_attente"]), ["MORT", "VIVANT"])
        src.new = []
        src.trades = {"VIVANT": {"price_sol": 1.2e-7, "n": 4}}          # seul VIVANT s'échange encore
        plus_tard = 1000 + int(CFG["lancements"]["attente_minutes"] * 60) + 5
        launches.run(self.ctx(st, src, plus_tard, CFG))
        self.assertEqual(list(mk["positions"]), ["VIVANT"])
        self.assertIn("toujours échangé", mk["positions"]["VIVANT"]["reason"])
        # MORT n'a pas encore de prix : on lui laisse quelques minutes de plus avant d'abandonner
        self.assertEqual(list(st["last_eval"]["lancements_attente"]), ["MORT"])
        launches.run(self.ctx(st, src, plus_tard + 5 * 60, CFG))
        self.assertEqual(st["last_eval"]["lancements_attente"], {})
        self.assertEqual(list(mk["positions"]), ["VIVANT"])

    def test_salle_d_attente_refuse_ce_qui_baisse(self):
        from bot.strategies import launches
        st, src = fresh(), LaunchSrc()
        cfg = _copy.deepcopy(CFG)
        cfg["lancements"]["survie_hausse_min_pct"] = 10
        src.new = [{"mint": "A", "name": "a", "symbol": "AAA", "price_sol": 1e-7, "mcap_sol": 30, "dev_sol": 1}]
        src.trades = {}
        launches.run(self.ctx(st, src, 1000, cfg))
        src.new, src.trades = [], {"A": {"price_sol": 1.05e-7, "n": 4}}   # +5 %, moins que les 10 % exigés
        launches.run(self.ctx(st, src, 1000 + int(cfg["lancements"]["attente_minutes"] * 60) + 5, cfg))
        self.assertEqual(list(st["markets"]["lancements"]["positions"]), [])

    def test_buy_take_profit_and_trailing(self):
        from bot.strategies import launches
        st, src = fresh(), LaunchSrc()
        src.new = [{"mint": "A", "name": "a", "symbol": "AAA", "price_sol": 1e-7, "mcap_sol": 30, "dev_sol": 1},
                   {"mint": "B", "name": "b", "symbol": "BBB", "price_sol": 1e-7, "mcap_sol": 300, "dev_sol": 1}]
        src.trades = {"A": {"price_sol": 1e-7, "n": 3}}
        launches.run(self.ctx(st, src, 1000))
        mk = st["markets"]["lancements"]
        self.assertEqual(list(mk["positions"]), ["A"])  # B refusé : market cap trop haut
        self.assertAlmostEqual(mk["positions"]["A"]["cost"], 3 * 1.0125, places=6)  # mise 3 % + frais
        src.trades = {"A": {"price_sol": 1.6e-7, "n": 5}}  # +60 % -> moitié vendue
        launches.run(self.ctx(st, src, 1030))
        self.assertTrue(mk["positions"]["A"]["tp_done"])
        src.trades = {"A": {"price_sol": 1.1e-7, "n": 5}}  # -31 % depuis le plus haut -> trailing
        launches.run(self.ctx(st, src, 1060))
        self.assertNotIn("A", mk["positions"])
        self.assertGreaterEqual(mk["cash"], 0)

    def test_dead_token_sold_at_half_price(self):
        from bot.strategies import launches
        st, src = fresh(), LaunchSrc()
        src.new = [{"mint": "A", "name": "a", "symbol": "AAA", "price_sol": 1e-7, "mcap_sol": 30, "dev_sol": 1}]
        launches.run(self.ctx(st, src, 1000))
        launches.run(self.ctx(st, src, 1000 + 6 * 60))  # aucun échange depuis 6 min
        t = st["closed_trades"][-1]
        self.assertIn("moitié prix", t["reason_out"])
        self.assertLess(t["pnl"], 0)


class TestLaunchesDexPrice(unittest.TestCase):
    def test_price_from_dexscreener(self):
        from bot.strategies import launches
        st, src = fresh(), LaunchSrc()
        src.new = [{"mint": "A", "name": "a", "symbol": "AAA", "price_sol": 1e-7, "mcap_sol": 30, "dev_sol": 1}]
        ctx = lambda now: {"st": st, "cfg": CFG_IMMEDIAT, "broker": PaperBroker(st), "prices": {},
                           "src": src, "buys_allowed": True, "now_s": now}
        launches.run(ctx(1000))
        entry = st["markets"]["lancements"]["positions"]["A"]["entry_price"]
        src.dex_best_pairs = lambda mints, prefer=None: {
            "A": {"priceUsd": str(entry * 1.6), "txns": {"m5": {"buys": 9, "sells": 4}}}}
        launches.run(ctx(1030))
        self.assertTrue(st["markets"]["lancements"]["positions"]["A"]["tp_done"])
        launches.run(ctx(1030 + 6 * 60))  # le token échange encore : pas de sortie à moitié prix
        self.assertNotIn("moitié prix", st["closed_trades"][-1]["reason_out"])

    def test_bugged_trades_are_cancelled_once(self):
        from bot.strategies import launches
        st = fresh()
        mk = st["markets"]["lancements"]
        mk["cash"] = 65.0
        st["closed_trades"].append({"market": "lancements", "pnl": -35.0})
        st["last_eval"].pop("lancements_v", None)
        launches.fix_v2(st, mk)
        launches.fix_v2(st, mk)
        self.assertAlmostEqual(mk["cash"], 100.0)
        self.assertEqual(len(st["trades_annules"]), 1)


class TestNewFeatures(unittest.TestCase):
    def test_weekly_rebalance_moves_cash_to_winners(self):
        st = fresh()
        st["markets"]["memecoins"]["cash"] = 200.0
        st["markets"]["or"]["cash"] = 150.0
        now = state.now_utc().strftime("%Y-%m-%dT%H:%M:%SZ")
        st["closed_trades"] += [{"market": "memecoins", "pnl": -2.0, "closed": now} for _ in range(6)]
        st["closed_trades"] += [{"market": "or", "pnl": 1.0, "closed": now} for _ in range(5)]
        before = sum(m["cash"] for m in st["markets"].values())
        moves = risk.rebalance(st, CFG)
        self.assertAlmostEqual(dict(moves)["memecoins"], -40.0)
        self.assertAlmostEqual(dict(moves)["or"], 40.0)
        self.assertAlmostEqual(sum(m["cash"] for m in st["markets"].values()), before)
        self.assertEqual(risk.rebalance(st, CFG), [])  # pas deux fois la même semaine

    def test_dumping_and_rug_words(self):
        c = CFG["memecoins"]
        self.assertTrue(memecoins.dumping(c, {"txns": {"m5": {"sells": 40, "buys": 5}}}))
        self.assertFalse(memecoins.dumping(c, {"txns": {"m5": {"sells": 20, "buys": 15}}}))
        ok, why = memecoins.check_rug(c, {"risks": [{"name": "Creator history of rugged tokens", "level": "warn"}],
                                          "lpLockedPct": 100})
        self.assertFalse(ok)


class TestBrain(unittest.TestCase):
    def test_validate_bounds_and_whitelist(self):
        from bot import brain
        ch = brain.validate([
            {"section": "memecoins", "parametre": "stop_pct", "valeur": 99, "raison": "x"},      # borné à 35
            {"section": "risque", "parametre": "perte_jour_max_pct", "valeur": 50},             # interdit
            {"section": "live", "parametre": "actif", "valeur": 1},                             # interdit
            {"section": "lancements", "parametre": "duree_max_minutes", "valeur": 12.4},
            {"section": "or", "parametre": "score_min", "valeur": 6},
            {"section": "or", "parametre": "objectif_r", "valeur": 4}], CFG)
        self.assertEqual(len(ch), 3)
        self.assertEqual(ch[0]["valeur"], 35)
        self.assertEqual(ch[1]["valeur"], 12)
        self.assertNotIn("risque", [c["section"] for c in ch])

    def test_apply_keeps_comments_and_sections(self):
        from bot import brain
        raw = open("config.yaml", encoding="utf-8").read()
        out = brain.apply_to_yaml(raw, [{"section": "lancements", "parametre": "stop_pct", "valeur": 25}])
        new = yaml.safe_load(out)
        self.assertEqual(new["lancements"]["stop_pct"], 25)
        self.assertEqual(new["memecoins"]["stop_pct"], CFG["memecoins"]["stop_pct"])  # autre section intacte
        self.assertEqual(out.count("#"), raw.count("#"))

    def test_summary_runs(self):
        from bot import brain
        s = brain.summarize(fresh(), CFG)
        self.assertIn("memecoins", s["marches"])


class TestBrainAutonomy(unittest.TestCase):
    def test_failed_experiment_is_reverted(self):
        from bot import brain
        raw = open("config.yaml", encoding="utf-8").read().replace("  stop_pct: 20\n", "  stop_pct: 25\n", 1)
        b = {"journal": [], "experiences": [{"date": "2026-01-01T00:00:00Z", "section": "memecoins", "parametre": "stop_pct",
                                             "avant": 20, "valeur": 25, "esp_avant": 0.5, "statut": "en test"}]}
        st = fresh()
        st["closed_trades"] += [{"market": "memecoins", "pnl": -1.0, "closed": "2026-02-01T00:00:00Z"} for _ in range(10)]
        out, msgs = brain.evaluate(b, st, raw)
        self.assertEqual(b["experiences"][0]["statut"], "annulé")
        self.assertEqual(yaml.safe_load(out)["memecoins"]["stop_pct"], 20)

    def test_theme_is_sanitized(self):
        from bot import brain
        t = brain.clean_theme({"accent": "red;}</style>", "accent2": "#7C5CFF", "titre": "<b>x</b>" * 9}, None)
        self.assertEqual(t["accent"], "#ff4fd8")
        self.assertEqual(t["accent2"], "#7c5cff")
        self.assertEqual(t["titre"], "MemeBot Pro")
