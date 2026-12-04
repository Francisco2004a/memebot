# GoldBot Pro – XAUUSD (MetaTrader 5)

Expert Advisor pour l'or sur MetaTrader 5 (prévu pour RaiseFX) : analyse H4/H1/M15, pullback + cassure du range asiatique, filtre news, TP partiel, break-even, trailing, limites de perte et notifications sur le téléphone.

## Installer ou mettre à jour sur le VPS

1. Installe MT5 de RaiseFX sur le VPS et ouvre-le une fois.
2. Ouvre **PowerShell** (clic droit sur le menu Démarrer → Windows PowerShell).
3. Colle cette ligne et appuie sur Entrée :

   ```
   [Net.ServicePointManager]::SecurityProtocol='Tls12'; irm https://raw.githubusercontent.com/Francisco2004a/memebot/goldbot/install.ps1 | iex
   ```

4. Dans MT5 : Navigateur → Expert Advisors → clic droit → **Actualiser**, puis glisse **GoldBot → GoldBot_Pro_XAUUSD** sur un graphique XAUUSD et active **Algo Trading**.

**Si le copier-coller ne marche pas**, tape ces 2 lignes courtes (Entrée après chacune). Au 1er lancement elles installent MT5 ; relance la 2e ligne une fois connecté à ton compte pour installer le bot :

   ```
   [Net.ServicePointManager]::SecurityProtocol=3072
   iex(irm github.com/Francisco2004a/memebot/raw/goldbot/go)
   ```

Pour mettre à jour : relance la même ligne. Si le bot tourne déjà sur un graphique, il se recharge tout seul.

## Fichiers

| Fichier | Rôle |
|---|---|
| `GoldBot_Pro_XAUUSD.mq5` | Le bot (code source MQL5) |
| `install.ps1` | Télécharge, installe et compile le bot dans MT5 |
| `install.bat` | Même chose en double-clic, si les fichiers sont déjà sur le VPS |

## Avant de passer en réel

- Backtest (Ctrl+R) : XAUUSD, M15, « Chaque tick basé sur des ticks réels », sur 1 à 2 ans.
- Au moins un mois sur un compte démo.
- Aucun bot ne garantit des gains : ne mets en réel que de l'argent que tu peux te permettre de perdre.
