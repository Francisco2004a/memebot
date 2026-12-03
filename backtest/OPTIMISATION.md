# 🔧 Optimisation walk-forward

_Générée le 2026-12-03T10:40:57Z (UTC). Entraînement sur 60 % de l'historique, validation sur les 40 % restants. Un réglage n'est appliqué que s'il gagne aussi sur la validation._

## ₿ Cryptos

36 combinaisons testées sur l'entraînement (60 % de la période), minimum 20 trades.

| | Réglages | Entraînement | Validation (jamais vue) | Pire baisse (valid.) |
|---|---|---|---|---|
| Actuels | stop_atr=2.0, trailing_atr=3.0, rsi_max=70, ema=(20, 50) | +56.4 % | -9.4 % | -11.7 % |
| Meilleurs à l'entraînement | stop_atr=1.5, trailing_atr=4.0, rsi_max=80, ema=(20, 50) | +136.6 % | **+4.3 %** | -12.2 % |

**✅ Appliqué** : les nouveaux réglages battent les actuels sur une période qu'ils n'avaient jamais vue.

<details><summary>Top 8 à l'entraînement</summary>

| Réglages | Rendement | Annuel | Pire baisse | Trades |
|---|---|---|---|---|
| stop_atr=1.5, trailing_atr=4.0, rsi_max=80, ema=(20, 50) | +136.6 % | +80.2 % | -26.8 % | 103 |
| stop_atr=1.5, trailing_atr=4.0, rsi_max=70, ema=(20, 50) | +133.4 % | +78.6 % | -27.8 % | 92 |
| stop_atr=2.0, trailing_atr=4.0, rsi_max=70, ema=(20, 50) | +113.6 % | +68.1 % | -24.1 % | 92 |
| stop_atr=2.0, trailing_atr=4.0, rsi_max=80, ema=(20, 50) | +122.5 % | +72.8 % | -26.0 % | 102 |
| stop_atr=3.0, trailing_atr=4.0, rsi_max=70, ema=(20, 50) | +77.4 % | +48.0 % | -19.4 % | 92 |
| stop_atr=3.0, trailing_atr=4.0, rsi_max=80, ema=(20, 50) | +83.0 % | +51.2 % | -20.8 % | 102 |
| stop_atr=1.5, trailing_atr=3.0, rsi_max=80, ema=(20, 50) | +74.0 % | +46.1 % | -27.6 % | 104 |
| stop_atr=2.0, trailing_atr=3.0, rsi_max=80, ema=(20, 50) | +65.2 % | +41.0 % | -27.2 % | 103 |

</details>

## 📈 Actions/ETF

48 combinaisons testées sur l'entraînement (60 % de la période), minimum 10 trades.

| | Réglages | Entraînement | Validation (jamais vue) | Pire baisse (valid.) |
|---|---|---|---|---|
| Actuels | top_momentum=3, momentum_periodes_jours=[63, 126, 252], stop_catastrophe_pct=15 | +49.7 % | +32.9 % | -28.8 % |
| Meilleurs à l'entraînement | top_momentum=2, momentum_periodes_jours=[126, 252], stop_catastrophe_pct=25 | +62.7 % | **+39.8 %** | -23.5 % |

**✅ Appliqué** : les nouveaux réglages battent les actuels sur une période qu'ils n'avaient jamais vue.

<details><summary>Top 8 à l'entraînement</summary>

| Réglages | Rendement | Annuel | Pire baisse | Trades |
|---|---|---|---|---|
| top_momentum=2, momentum_periodes_jours=[126, 252], stop_catastrophe_pct=25 | +62.7 % | +22.8 % | -20.9 % | 16 |
| top_momentum=3, momentum_periodes_jours=[126, 252], stop_catastrophe_pct=15 | +50.1 % | +18.7 % | -18.4 % | 19 |
| top_momentum=3, momentum_periodes_jours=[126, 252], stop_catastrophe_pct=25 | +50.1 % | +18.7 % | -18.4 % | 19 |
| top_momentum=3, momentum_periodes_jours=[252], stop_catastrophe_pct=10 | +48.8 % | +18.3 % | -18.3 % | 19 |
| top_momentum=3, momentum_periodes_jours=[252], stop_catastrophe_pct=15 | +48.8 % | +18.3 % | -18.3 % | 19 |
| top_momentum=3, momentum_periodes_jours=[252], stop_catastrophe_pct=25 | +48.8 % | +18.3 % | -18.3 % | 19 |
| top_momentum=2, momentum_periodes_jours=[126, 252], stop_catastrophe_pct=10 | +56.1 % | +20.7 % | -20.9 % | 17 |
| top_momentum=3, momentum_periodes_jours=[63, 126, 252], stop_catastrophe_pct=15 | +49.7 % | +18.6 % | -18.8 % | 23 |

</details>

