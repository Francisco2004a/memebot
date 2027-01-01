# 🔧 Optimisation walk-forward

_Générée le 2027-01-01T11:46:54Z (UTC). Entraînement sur 60 % de l'historique, validation sur les 40 % restants. Un réglage n'est appliqué que s'il gagne aussi sur la validation._

## ₿ Cryptos

60 combinaisons testées sur l'entraînement (60 % de la période), minimum 20 trades.

| | Réglages | Entraînement | Validation (jamais vue) | Pire baisse (valid.) |
|---|---|---|---|---|
| Actuels | mode=tendance_4h, stop_atr=1.5, trailing_atr=4.0, rsi_max=80, ema=(20, 50) | +132.3 % | +4.4 % | -12.1 % |
| Meilleurs à l'entraînement | mode=tendance_4h, stop_atr=1.5, trailing_atr=4.0, rsi_max=80, ema=(20, 50) | +132.3 % | **+4.4 %** | -12.1 % |

**✅ Les réglages actuels sont déjà les meilleurs.**

**Duel des stratégies** (meilleur réglage de chacune) :

| Stratégie | Réglages | Entraînement | Validation | Trades (entr.) |
|---|---|---|---|---|
| tendance_4h | stop_atr=1.5, trailing_atr=4.0, rsi_max=80, ema=(20, 50) | +132.3 % | +4.4 % | 100 |
| tsmom | tsmom_periodes_jours=[7, 28, 90], tsmom_vol_cible_pct=40, positions_max=5 | +19.7 % | -25.1 % | 86 |

<details><summary>Top 8 à l'entraînement</summary>

| Réglages | Rendement | Annuel | Pire baisse | Trades |
|---|---|---|---|---|
| mode=tendance_4h, stop_atr=1.5, trailing_atr=4.0, rsi_max=80, ema=(20, 50) | +132.3 % | +78.0 % | -26.8 % | 100 |
| mode=tendance_4h, stop_atr=2.0, trailing_atr=4.0, rsi_max=70, ema=(20, 50) | +111.3 % | +66.8 % | -24.1 % | 89 |
| mode=tendance_4h, stop_atr=2.0, trailing_atr=4.0, rsi_max=80, ema=(20, 50) | +120.2 % | +71.6 % | -26.0 % | 99 |
| mode=tendance_4h, stop_atr=1.5, trailing_atr=4.0, rsi_max=70, ema=(20, 50) | +129.3 % | +76.4 % | -27.8 % | 89 |
| mode=tendance_4h, stop_atr=3.0, trailing_atr=4.0, rsi_max=70, ema=(20, 50) | +76.1 % | +47.2 % | -19.4 % | 89 |
| mode=tendance_4h, stop_atr=3.0, trailing_atr=4.0, rsi_max=80, ema=(20, 50) | +81.8 % | +50.5 % | -20.8 % | 99 |
| mode=tendance_4h, stop_atr=1.5, trailing_atr=3.0, rsi_max=80, ema=(20, 50) | +70.6 % | +44.1 % | -27.6 % | 101 |
| mode=tendance_4h, stop_atr=2.0, trailing_atr=3.0, rsi_max=80, ema=(20, 50) | +63.3 % | +39.9 % | -27.2 % | 100 |

</details>

## 📈 Actions/ETF

48 combinaisons testées sur l'entraînement (60 % de la période), minimum 10 trades.

| | Réglages | Entraînement | Validation (jamais vue) | Pire baisse (valid.) |
|---|---|---|---|---|
| Actuels | top_momentum=2, momentum_periodes_jours=[126, 252], stop_catastrophe_pct=25 | +59.4 % | +35.2 % | -25.9 % |
| Meilleurs à l'entraînement | top_momentum=2, momentum_periodes_jours=[126, 252], stop_catastrophe_pct=25 | +59.4 % | **+35.2 %** | -25.9 % |

**✅ Les réglages actuels sont déjà les meilleurs.**

<details><summary>Top 8 à l'entraînement</summary>

| Réglages | Rendement | Annuel | Pire baisse | Trades |
|---|---|---|---|---|
| top_momentum=2, momentum_periodes_jours=[126, 252], stop_catastrophe_pct=25 | +59.4 % | +21.9 % | -20.9 % | 15 |
| top_momentum=3, momentum_periodes_jours=[63, 126, 252], stop_catastrophe_pct=15 | +51.7 % | +19.3 % | -18.8 % | 20 |
| top_momentum=3, momentum_periodes_jours=[63, 126, 252], stop_catastrophe_pct=25 | +51.7 % | +19.3 % | -18.8 % | 20 |
| top_momentum=3, momentum_periodes_jours=[252], stop_catastrophe_pct=25 | +47.2 % | +17.8 % | -18.5 % | 18 |
| top_momentum=3, momentum_periodes_jours=[63, 126, 252], stop_catastrophe_pct=10 | +48.1 % | +18.1 % | -18.8 % | 21 |
| top_momentum=3, momentum_periodes_jours=[126, 252], stop_catastrophe_pct=15 | +46.6 % | +17.6 % | -18.4 % | 19 |
| top_momentum=3, momentum_periodes_jours=[126, 252], stop_catastrophe_pct=25 | +46.6 % | +17.6 % | -18.4 % | 19 |
| top_momentum=3, momentum_periodes_jours=[252], stop_catastrophe_pct=15 | +46.7 % | +17.6 % | -18.5 % | 18 |

</details>

