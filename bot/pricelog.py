"""📈 L'historique de prix de chaque position ouverte.

Le bot connaissait le prix d'entrée et le prix actuel, mais rien entre les deux : impossible de
voir la forme d'un trade. Ici on garde une courbe par position, échantillonnée à intervalle
régulier, et on la recopie dans le trade au moment de la vente pour pouvoir la relire après coup.

Format compact, parce que data/state.json est lu et écrit toutes les 3 minutes :
    pos["hist"] = [[secondes_epoch, prix], ...]   au plus MAX points
"""
MAX = 180
# un point toutes les N secondes, par marché : les memecoins bougent vite, pas les actions
PAS = {"memecoins": 60, "lancements": 30, "crypto": 300, "or": 300, "actions": 900}
GARDE_TRADE = 48          # points conservés dans un trade clôturé


def record(st, prices, now_ms):
    """Ajoute un point à chaque position ouverte, si le pas de temps est écoulé."""
    now = int(now_ms / 1000)
    for market, mk in st.get("markets", {}).items():
        pas = PAS.get(market, 300)
        for sym, p in mk.get("positions", {}).items():
            try:
                px = float(prices.get(f"{market}:{sym}") or p.get("last_price") or p.get("entry_price") or 0)
            except (TypeError, ValueError):
                continue
            if px <= 0:
                continue
            h = p.get("hist")
            if not isinstance(h, list):
                # premier point : on part du prix d'entrée, à l'heure d'ouverture
                h = p["hist"] = [[_sec(p.get("opened")) or now, round(float(p.get("entry_price") or px), 12)]]
            if now - h[-1][0] < pas:
                h[-1][1] = round(px, 12)      # on rafraîchit le dernier point sans en créer un
                continue
            h.append([now, round(px, 12)])
            if len(h) > MAX:
                del h[:len(h) - MAX]


def _sec(iso_txt):
    """2026-12-03T15:12:36Z -> secondes epoch (0 si illisible)."""
    import calendar
    import time
    try:
        return calendar.timegm(time.strptime(str(iso_txt)[:19], "%Y-%m-%dT%H:%M:%S"))
    except (ValueError, TypeError):
        return 0


def thin(hist, n=GARDE_TRADE):
    """Réduit une courbe à n points en gardant le premier, le dernier et la forme générale."""
    h = [x for x in (hist or []) if isinstance(x, (list, tuple)) and len(x) == 2]
    if len(h) <= n:
        return [[int(a), float(b)] for a, b in h]
    pas = (len(h) - 1) / (n - 1)
    out = [h[min(len(h) - 1, int(round(i * pas)))] for i in range(n)]
    out[-1] = h[-1]
    return [[int(a), float(b)] for a, b in out]
