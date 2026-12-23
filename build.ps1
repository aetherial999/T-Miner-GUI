param(
    [switch]$NoClean
)

$ErrorActionPreference = "Stop"
$Root = $PSScriptRoot
Set-Location $Root

$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    Write-Host "Создаю виртуальное окружение .venv..."
    python -m venv .venv
}

Write-Host "Устанавливаю зависимости..."
& $Python -m pip install --upgrade pip
& $Python -m pip install -r (Join-Path $Root "requirements-dev.txt")

Write-Host "Генерирую иконку..."
& $Python (Join-Path $Root "tools\make_icon.py")

if (-not $NoClean) {
    Write-Host "Очищаю предыдущую сборку..."
    Remove-Item -Recurse -Force (Join-Path $Root "build") -ErrorAction SilentlyContinue
    Remove-Item -Recurse -Force (Join-Path $Root "dist") -ErrorAction SilentlyContinue
}

Write-Host "Собираю один exe (это может занять несколько минут)..."
& $Python -m PyInstaller --noconfirm --clean (Join-Path $Root "t_miner_gui.spec")
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller завершился с ошибкой (код $LASTEXITCODE). Если exe запущен — закройте его и повторите сборку."
}

$Exe = Join-Path $Root "dist\T-Miner.exe"
if (Test-Path $Exe) {
    $SizeMb = [math]::Round((Get-Item $Exe).Length / 1MB, 1)
    Write-Host ""
    Write-Host "Готово: $Exe ($SizeMb МБ)" -ForegroundColor Green
} else {
    throw "Сборка не создала dist\T-Miner.exe"
}
