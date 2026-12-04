# ======================================================================
#  GoldBot - commande unique pour le VPS (a taper a la main si besoin)
#   1er lancement : telecharge et ouvre l'installateur officiel de MT5
#   2e lancement  : installe / met a jour le bot (install.ps1)
#
#  Dans PowerShell, tape ces 2 lignes (Entree apres chacune) :
#    [Net.ServicePointManager]::SecurityProtocol=3072
#    iex(irm github.com/Francisco2004a/memebot/raw/goldbot/go)
# ======================================================================

function Start-GoldBot {
    $ErrorActionPreference = 'Stop'
    $ProgressPreference    = 'SilentlyContinue'
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

    $base  = Join-Path $env:APPDATA 'MetaQuotes\Terminal'
    $terms = @(Get-ChildItem -Path $base -Directory -ErrorAction SilentlyContinue |
               Where-Object { Test-Path (Join-Path $_.FullName 'MQL5\Experts') })

    if ($terms.Count -eq 0) {
        Write-Host ''
        Write-Host '=== MetaTrader 5 n''est pas encore installe ===' -ForegroundColor Cyan
        Write-Host 'Telechargement de l''installateur officiel de MetaQuotes...'
        $setup = Join-Path $env:TEMP 'mt5setup.exe'
        Invoke-WebRequest -UseBasicParsing -Uri 'https://download.mql5.com/cdn/web/metaquotes.software.corp/mt5/mt5setup.exe' -OutFile $setup
        Start-Process -FilePath $setup
        Write-Host ''
        Write-Host '1. Dans la fenetre qui s''ouvre : Oui, Suivant, puis Terminer.' -ForegroundColor Yellow
        Write-Host '2. Dans MT5, connecte-toi a ton compte RaiseFX (recherche : Raise).' -ForegroundColor Yellow
        Write-Host '3. Reviens ici, appuie sur la fleche du haut puis Entree : le bot s''installe.' -ForegroundColor Yellow
        return
    }

    Write-Host 'MetaTrader 5 est installe : installation du bot...' -ForegroundColor Cyan
    Invoke-Expression (Invoke-RestMethod -Uri 'https://raw.githubusercontent.com/Francisco2004a/memebot/goldbot/install.ps1')
}

try {
    Start-GoldBot
} catch {
    Write-Host "ERREUR : $($_.Exception.Message)" -ForegroundColor Red
}
