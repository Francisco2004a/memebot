# ======================================================================
#  MemeBot - installation sur le VPS Windows (tourne 24h/24, meme sans toi)
#
#  Dans PowerShell (administrateur), tape ces 2 lignes :
#    [Net.ServicePointManager]::SecurityProtocol=3072
#    iex(irm github.com/francisco2004a/memebot/raw/main/vps/install.ps1)
#
#  Le script installe Python et Git, telecharge le bot dans C:\memebot,
#  et cree une tache Windows qui le lance au demarrage du VPS et le relance s'il s'arrete.
#  Relance la meme commande pour reparer ou mettre a jour l'installation.
# ======================================================================

function Get-MemeFile([string]$Url, [string]$Out) {
    Remove-Item $Out -ErrorAction SilentlyContinue
    $curl = Get-Command curl.exe -ErrorAction SilentlyContinue
    if ($curl) {
        & $curl.Path -sSL --fail -o $Out $Url
        if ($LASTEXITCODE -eq 0 -and (Test-Path $Out)) { return }
    }
    Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile $Out
}

function Install-MemeBot {
    $ErrorActionPreference = 'Continue'   # les erreurs sont verifiees a chaque etape
    $ProgressPreference    = 'SilentlyContinue'
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $dir = 'C:\memebot'
    $py  = 'C:\Program Files\Python312\python.exe'
    $git = 'C:\Program Files\Git\cmd\git.exe'

    Write-Host ''
    Write-Host '=== MemeBot : installation sur le VPS ===' -ForegroundColor Cyan

    # 1. Python
    if (-not (Test-Path $py)) {
        Write-Host '[1/6] Installation de Python (1 a 2 min)...'
        $f = Join-Path $env:TEMP 'python-setup.exe'
        Get-MemeFile 'https://www.python.org/ftp/python/3.12.8/python-3.12.8-amd64.exe' $f
        Start-Process -FilePath $f -ArgumentList '/quiet InstallAllUsers=1 PrependPath=1 Include_test=0' -Wait
    } else { Write-Host '[1/6] Python deja installe.' }
    if (-not (Test-Path $py)) { throw 'Python ne s''est pas installe.' }

    # 2. Git
    if (-not (Test-Path $git)) {
        Write-Host '[2/6] Installation de Git (1 a 2 min)...'
        $f = Join-Path $env:TEMP 'git-setup.exe'
        Get-MemeFile 'https://github.com/git-for-windows/git/releases/download/v2.47.1.windows.1/Git-2.47.1-64-bit.exe' $f
        Start-Process -FilePath $f -ArgumentList '/VERYSILENT /NORESTART /SUPPRESSMSGBOXES' -Wait
    } else { Write-Host '[2/6] Git deja installe.' }
    if (-not (Test-Path $git)) { throw 'Git ne s''est pas installe.' }
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')

    # 3. Codes secrets (gardes uniquement sur le VPS, jamais envoyes sur GitHub)
    Write-Host ''
    Write-Host '[3/6] Codes (ils restent sur le VPS) :' -ForegroundColor Yellow
    $token = (Read-Host 'Token GitHub (commence par ghp_)').Trim()
    if ($token -notlike 'ghp_*' -and $token -notlike 'github_pat_*') { throw 'Token GitHub invalide : il doit commencer par ghp_' }
    $tg   = (Read-Host 'Token du bot Telegram (Entree pour passer)').Trim()
    $chat = (Read-Host 'Chat ID Telegram (Entree pour passer)').Trim()
    $url  = "https://x-access-token:$token@github.com/Francisco2004a/memebot.git"

    # 4. Telechargement du bot
    & $git config --system --add safe.directory 'C:/memebot' 2>$null
    if (Test-Path "$dir\.git") {
        Write-Host '[4/6] Mise a jour du bot...'
        & $git -C $dir remote set-url origin $url
        & $git -C $dir pull --rebase --autostash -X theirs -q
    } else {
        Write-Host '[4/6] Telechargement du bot dans C:\memebot...'
        & $git clone -q --depth 50 $url $dir
    }
    if (-not (Test-Path "$dir\bot\vps.py")) { throw 'Telechargement du bot impossible : verifie le token GitHub.' }
    & $git -C $dir config user.name 'memebot'
    & $git -C $dir config user.email 'memebot@users.noreply.github.com'

    # 5. Bibliotheques Python
    Write-Host '[5/6] Installation des bibliotheques Python (2 a 3 min)...'
    & $py -m pip install -q --upgrade pip 2>$null
    & $py -m pip install -q -r "$dir\requirements.txt"
    if ($LASTEXITCODE -ne 0) { throw 'Installation des bibliotheques Python impossible.' }

    # 6. Lancement automatique (au demarrage du VPS, relance si arret)
    Write-Host '[6/6] Creation de la tache de lancement automatique...'
    Set-Content -Path "$dir\.env" -Encoding ASCII -Value @("TELEGRAM_TOKEN=$tg", "TELEGRAM_CHAT_ID=$chat")
    Set-Content -Path "$dir\vps_run.bat" -Encoding ASCII -Value @(
        '@echo off',
        'cd /d C:\memebot',
        'set PYTHONUTF8=1',
        'for /f "usebackq tokens=1,* delims==" %%a in (".env") do set "%%a=%%b"',
        ':boucle',
        '"C:\Program Files\Python312\python.exe" -m bot.vps >> vps.log 2>&1',
        'ping -n 11 127.0.0.1 >nul',
        'goto boucle')
    Unregister-ScheduledTask -TaskName 'MemeBot' -Confirm:$false -ErrorAction SilentlyContinue
    $action    = New-ScheduledTaskAction -Execute 'cmd.exe' -Argument '/c "C:\memebot\vps_run.bat"' -WorkingDirectory $dir
    $trigger   = New-ScheduledTaskTrigger -AtStartup
    $principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
    $settings  = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -StartWhenAvailable `
                 -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    Register-ScheduledTask -TaskName 'MemeBot' -Action $action -Trigger $trigger -Principal $principal -Settings $settings | Out-Null
    Start-ScheduledTask -TaskName 'MemeBot'

    Start-Sleep -Seconds 20
    Write-Host ''
    if (Test-Path "$dir\vps.log") {
        Write-Host 'Dernieres lignes du journal du bot :'
        Get-Content "$dir\vps.log" -Tail 5 | ForEach-Object { Write-Host "  $_" }
    }
    Write-Host ''
    Write-Host 'MemeBot tourne maintenant sur le VPS, 24h/24.' -ForegroundColor Green
    Write-Host 'Il redemarre tout seul avec le VPS. La boucle GitHub s''arrete d''elle-meme.'
    Write-Host 'Journal : C:\memebot\vps.log'
}

try {
    Install-MemeBot
} catch {
    Write-Host "ERREUR : $($_.Exception.Message)" -ForegroundColor Red
}
