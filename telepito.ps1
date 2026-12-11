$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

function Lepes($szoveg) { Write-Host "`n==> $szoveg" -ForegroundColor Cyan }
function UtvonalFrissit {
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" +
                [Environment]::GetEnvironmentVariable("Path", "User") + ";" +
                "$env:USERPROFILE\.local\bin;$env:LOCALAPPDATA\Programs\Ollama"
}
function OllamaFut {
    try { Invoke-RestMethod -Uri "http://localhost:11434/api/version" -TimeoutSec 3 | Out-Null; return $true } catch { return $false }
}

Write-Host "Kovacs telepito - helyi kodolo AI (Ollama)" -ForegroundColor Green

Lepes "Ollama"
UtvonalFrissit
if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        throw "Nincs winget. Telepitsd az 'App Installer'-t a Microsoft Store-bol, aztan futtasd ujra."
    }
    winget install -e --id Ollama.Ollama --accept-package-agreements --accept-source-agreements --silent
    UtvonalFrissit
}
if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) { throw "Az Ollama telepitese nem sikerult." }
if (-not (OllamaFut)) {
    Start-Process ollama -ArgumentList "serve" -WindowStyle Hidden
    for ($i = 0; $i -lt 30 -and -not (OllamaFut); $i++) { Start-Sleep 1 }
}
if (-not (OllamaFut)) { throw "Az Ollama nem indult el. Inditsd el a Start menubol, aztan futtasd ujra." }
Write-Host "Ollama fut."

Lepes "uv (Python-kezelo)"
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Invoke-RestMethod https://astral.sh/uv/install.ps1 | Invoke-Expression
    UtvonalFrissit
}
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { throw "Az uv telepitese nem sikerult." }

Lepes "Kovacs"
uv tool install --force --python 3.13 "https://github.com/Botirocky/kovacs/archive/refs/heads/main.zip"
if ($LASTEXITCODE -ne 0) { throw "A Kovacs telepitese nem sikerult." }
uv tool update-shell | Out-Null
UtvonalFrissit

Lepes "Modell kivalasztasa"
$ramGB = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB)
if ($ramGB -ge 32) { $modell = "qwen3.6:35b-a3b"; $meret = "22 GB" }
elseif ($ramGB -ge 16) { $modell = "qwen3:8b"; $meret = "5 GB" }
else { $modell = "qwen3:4b"; $meret = "2,5 GB" }
Write-Host "RAM: $ramGB GB -> $modell ($meret letoltes)"
[Environment]::SetEnvironmentVariable("KOVACS_MODEL", $modell, "User")
$env:KOVACS_MODEL = $modell

Lepes "Modell letoltese (eltarthat egy darabig)"
ollama pull $modell
if ($LASTEXITCODE -ne 0) { throw "A modell letoltese nem sikerult. Probald ujra: ollama pull $modell" }

Lepes "Parancsikon az asztalra"
$exe = Join-Path $env:USERPROFILE ".local\bin\kovacs.exe"
if (Test-Path $exe) {
    $ikon = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath("Desktop")) "Kovacs.lnk"))
    $ikon.TargetPath = $exe
    $ikon.WorkingDirectory = [Environment]::GetFolderPath("MyDocuments")
    $ikon.Save()
    Write-Host "Kesz: Kovacs ikon az asztalon."
}

Write-Host "`nKESZ!" -ForegroundColor Green
Write-Host "Inditas: dupla katt az asztali Kovacs ikonra,"
Write-Host "vagy nyiss egy UJ terminalt a projekted mappajaban, es ird be: kovacs"
