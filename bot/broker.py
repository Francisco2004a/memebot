"""Courtier fictif : exécute les ordres avec frais et slippage réalistes.
Un résultat paper sans frais ne compte pas."""
from .state import fmt_px, iso, log


class PaperBroker:
    def __init__(self, state, record=False):
        self.st = state
        self.record = record
        self.events = []  # achats/ventes de ce passage -> alertes Telegram avec graphique

    def buy(self, market, symbol, price, qty, fee_pct, slip_pct, stop, reason, extra=None, chart=None):
        mk = self.st["markets"][market]
        fill = price * (1 + slip_pct / 100)
        cost = fill * qty
        fee = cost * fee_pct / 100
        if cost + fee > mk["cash"] + 1e-9:
            log(self.st, f"[{market}] achat {symbol} refusé : cash insuffisant")
            return None
        mk["cash"] -= cost + fee
        pos = {
            "symbol": symbol, "qty": qty, "entry_price": fill, "signal_price": price,
            "cost": cost + fee, "fees": fee, "stop": stop, "initial_stop": stop,
            "highest": fill, "opened": iso(), "reason": reason, "tp_done": False,
            "realized": 0.0,
        }
        if extra:
            pos.update(extra)
        mk["positions"][symbol] = pos
        msg = (f"🟢 ACHAT [{market}] {symbol} {qty:,.0f} @ {fmt_px(fill)} "
               f"(≈{cost:.2f}$, stop {fmt_px(stop)}) — {reason}")
        log(self.st, msg)
        if self.record:
            self.events.append({"kind": "ACHAT", "market": market, "symbol": symbol,
                                "name": pos.get("name", symbol), "price": fill, "qty": qty,
                                "value": cost, "stop": stop, "reason": reason, "chart": chart,
                                "pair_url": pos.get("pair_url", "")})
        return pos

    def sell(self, market, symbol, price, fee_pct, slip_pct, reason, fraction=1.0, chart=None):
        mk = self.st["markets"][market]
        pos = mk["positions"].get(symbol)
        if not pos:
            return None
        qty = pos["qty"] * fraction
        fill = price * (1 - slip_pct / 100)
        gross = fill * qty
        fee = gross * fee_pct / 100
        proceeds = gross - fee
        cost_part = pos["cost"] * fraction
        pnl = proceeds - cost_part
        mk["cash"] += proceeds
        name = pos.get("name", symbol)
        trade = {
            "market": market, "symbol": symbol, "qty": qty,
            "entry": pos["entry_price"], "exit": fill,
            "cost": cost_part, "proceeds": proceeds, "pnl": pnl,
            "pnl_pct": pnl / cost_part * 100 if cost_part else 0,
            "fees": pos["fees"] * fraction + fee,
            "opened": pos["opened"], "closed": iso(),
            "reason_in": pos["reason"], "reason_out": reason,
            "partial": fraction < 0.999,
        }
        from .pricelog import thin
        courbe = thin(pos.get("hist"))
        if len(courbe) >= 3:
            trade["hist"] = courbe   # la forme du trade, relisible après coup
        if pos.get("met"):
            trade["met"] = pos["met"]        # ce que valait le jeton à l'achat : donnée d'apprentissage
        if pos.get("initial_stop"):
            trade["stop0"] = pos["initial_stop"]
        self.st["closed_trades"].append(trade)
        if fraction >= 0.999:
            del mk["positions"][symbol]
        else:
            pos["qty"] -= qty
            pos["cost"] -= cost_part
            pos["fees"] *= (1 - fraction)
        emoji = "✅" if pnl >= 0 else "🔴"
        msg = (f"{emoji} VENTE [{market}] {symbol} {qty:,.0f} @ {fmt_px(fill)} "
               f"P&L {pnl:+.2f}$ ({trade['pnl_pct']:+.1f} %) — {reason}")
        log(self.st, msg)
        if self.record:
            self.events.append({"kind": "VENTE", "market": market, "symbol": symbol, "name": name,
                                "price": fill, "entry": trade["entry"], "stop": pos.get("stop"),
                                "pnl": pnl, "pnl_pct": trade["pnl_pct"], "reason": reason,
                                "reason_in": trade["reason_in"], "partial": trade["partial"],
                                "opened": trade["opened"], "chart": chart, "fraction": fraction,
                                "pair_url": pos.get("pair_url", "")})
        return trade
