# ======================================================================
#  GoldBot Pro (XAUUSD) - installation / mise a jour sur le VPS Windows
#
#  Dans PowerShell sur le VPS, colle cette ligne :
#  [Net.ServicePointManager]::SecurityProtocol='Tls12'; irm https://raw.githubusercontent.com/Francisco2004a/memebot/goldbot/install.ps1 | iex
#
#  Le script :
#   1. telecharge la derniere version du bot
#   2. trouve MetaTrader 5 (RaiseFX) sur le VPS
#   3. copie le bot dans MQL5\Experts\GoldBot
#   4. le compile avec MetaEditor et affiche le resultat
#  Relance la meme ligne pour mettre a jour le bot.
# ======================================================================

$GoldBotBaseUrl = 'https://raw.githubusercontent.com/Francisco2004a/memebot/goldbot'
$GoldBotFile    = 'GoldBot_Pro_XAUUSD.mq5'

# Lit un fichier texte en UTF-16 (format MetaTrader) ou en UTF-8
function Read-GoldBotText([string]$Path) {
    $b = [IO.File]::ReadAllBytes($Path)
    if ($b.Length -ge 2 -and $b[0] -eq 0xFF -and $b[1] -eq 0xFE) {
        $s = [Text.Encoding]::Unicode.GetString($b, 2, $b.Length - 2)
    } elseif ($b.Length -ge 2 -and $b[1] -eq 0) {
        $s = [Text.Encoding]::Unicode.GetString($b)
    } else {
        $s = [Text.Encoding]::UTF8.GetString($b)
    }
    return $s.Trim([char]0xFEFF, [char]0, [char]32, [char]13, [char]10, [char]9)
}

# Trouve MetaEditor du terminal (via origin.txt), sinon dans Program Files
function Find-GoldBotEditor([string]$TerminalDir) {
    $origin = Join-Path $TerminalDir 'origin.txt'
    if (Test-Path $origin) {
        $inst = Read-GoldBotText $origin
        if ($inst) {
            $cand = Join-Path $inst 'metaeditor64.exe'
            if (Test-Path $cand) { return $cand }
        }
    }
    $roots = @('C:\Program Files', 'C:\Program Files (x86)') | Where-Object { Test-Path $_ }
    $found = Get-ChildItem -Path $roots -Filter 'metaeditor64.exe' -Recurse -Depth 2 -ErrorAction SilentlyContinue |
             Select-Object -First 1
    if ($found) { return $found.FullName }
    return $null
}

function Install-GoldBot {
    $ErrorActionPreference = 'Stop'
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

    Write-Host ''
    Write-Host '=== GoldBot Pro : installation sur le VPS ===' -ForegroundColor Cyan

    # 1. Recuperer le bot (fichier a cote du script, sinon telechargement)
    $src  = Join-Path $env:TEMP $GoldBotFile
    $here = $null
    if ($PSScriptRoot) { $here = Join-Path $PSScriptRoot $GoldBotFile }
    if ($here -and (Test-Path $here)) {
        Copy-Item $here $src -Force
        Write-Host '[1/4] Bot trouve a cote du script.'
    } else {
        Write-Host '[1/4] Telechargement de la derniere version...'
        Invoke-WebRequest -UseBasicParsing -Uri "$GoldBotBaseUrl/$GoldBotFile" -OutFile $src
    }
    if ((Get-Item $src).Length -lt 10000) {
        throw "Le fichier telecharge est invalide. Verifie l'adresse : $GoldBotBaseUrl/$GoldBotFile"
    }

    # 2. Trouver MetaTrader 5
    $base  = Join-Path $env:APPDATA 'MetaQuotes\Terminal'
    $terms = @(Get-ChildItem -Path $base -Directory -ErrorAction SilentlyContinue |
               Where-Object { Test-Path (Join-Path $_.FullName 'MQL5\Experts') })
    if ($terms.Count -eq 0) {
        throw 'MetaTrader 5 introuvable. Installe MT5 de RaiseFX, ouvre-le une fois, puis relance la commande.'
    }
    Write-Host "[2/4] MetaTrader 5 trouve ($($terms.Count) installation(s))."

    $ok = 0
    foreach ($t in $terms) {
        # 3. Copier le bot dans MQL5\Experts\GoldBot
        $dir  = Join-Path $t.FullName 'MQL5\Experts\GoldBot'
        New-Item -ItemType Directory -Force -Path $dir | Out-Null
        $dest = Join-Path $dir $GoldBotFile
        Copy-Item $src $dest -Force
        Write-Host "[3/4] Copie dans $dest"

        # 4. Compiler avec MetaEditor
        $editor = Find-GoldBotEditor $t.FullName
        if (-not $editor) {
            Write-Warning 'MetaEditor introuvable : ouvre le fichier dans MetaEditor et appuie sur F7.'
            continue
        }
        $ex5    = [IO.Path]::ChangeExtension($dest, '.ex5')
        $log    = Join-Path $env:TEMP 'goldbot_compile.log'
        $before = [datetime]::MinValue
        if (Test-Path $ex5) { $before = (Get-Item $ex5).LastWriteTime }
        Remove-Item $log -ErrorAction SilentlyContinue
        Write-Host '[4/4] Compilation avec MetaEditor...'
        Start-Process -FilePath $editor -ArgumentList @("/compile:`"$dest`"", "/log:`"$log`"") -Wait -WindowStyle Hidden

        $text = ''
        $altLog = [IO.Path]::ChangeExtension($dest, '.log')
        if (Test-Path $log) { $text = Read-GoldBotText $log }
        elseif (Test-Path $altLog) { $text = Read-GoldBotText $altLog; $log = $altLog }
        $lines = @($text -split "`r?`n" | Where-Object { $_ -match 'error|warning|result' })
        $built = (Test-Path $ex5) -and ((Get-Item $ex5).LastWriteTime -gt $before)
        if ($built) {
            $ok++
            Write-Host '      Compilation reussie.' -ForegroundColor Green
            $lines | Select-Object -Last 1 | ForEach-Object { Write-Host "      $_" }
        } else {
            Write-Host '      La compilation a echoue :' -ForegroundColor Red
            $lines | Select-Object -First 15 | ForEach-Object { Write-Host "      $_" }
            Write-Host "      Journal complet : $log"
        }
    }

    Write-Host ''
    if ($ok -gt 0) {
        Write-Host 'GoldBot Pro est installe !' -ForegroundColor Green
        Write-Host 'Dans MT5 : Navigateur > Expert Advisors > clic droit > Actualiser,'
        Write-Host 'puis glisse GoldBot > GoldBot_Pro_XAUUSD sur un graphique XAUUSD.'
        Write-Host 'Si le bot tourne deja sur un graphique, il se recharge tout seul avec la nouvelle version.'
    } else {
        Write-Host 'Installation incomplete : envoie une capture de cette fenetre a Claude.' -ForegroundColor Yellow
    }
}

try {
    Install-GoldBot
} catch {
    Write-Host "ERREUR : $($_.Exception.Message)" -ForegroundColor Red
}
