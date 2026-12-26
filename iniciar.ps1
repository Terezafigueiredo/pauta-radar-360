# Pauta Radar 360: inicialização em um comando (Windows / PowerShell)
#   powershell -ExecutionPolicy Bypass -File .\iniciar.ps1          painel com o banco fictício, sem IA
#   powershell -ExecutionPolicy Bypass -File .\iniciar.ps1 -ComIA   prepara também o Ollama + qwen3:8b (~5,2 GB)
param([switch]$ComIA)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

function Invoke-Uv {
  if (Get-Command uv -ErrorAction SilentlyContinue) { & uv @args } else { & python -m uv @args } }

Write-Host "`n== Pauta Radar 360 ==  (DADOS FICTÍCIOS)" -ForegroundColor Yellow
Write-Host "[1/3] Ambiente Python (uv sync)..."
Invoke-Uv sync --quiet
if ($LASTEXITCODE -ne 0) { throw "Falha no 'uv sync'. Instale o uv: https://docs.astral.sh/uv/" }

if ($ComIA) {
  Write-Host "[2/3] IA local (Ollama)..."
  $ollama = (Get-Command ollama -ErrorAction SilentlyContinue).Source
  if (-not $ollama) { $ollama = "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe" }
  if (-not (Test-Path $ollama)) { throw "Ollama não encontrado. Instale em https://ollama.com" }
  try { Invoke-RestMethod http://127.0.0.1:11434/api/version -TimeoutSec 2 | Out-Null }
  catch { Start-Process $ollama -ArgumentList "serve" -WindowStyle Hidden; Start-Sleep -Seconds 4 }
  $tags = Invoke-RestMethod http://127.0.0.1:11434/api/tags -TimeoutSec 5
  if (-not ($tags.models.name -contains "qwen3:8b")) {
    Write-Host "      Baixando qwen3:8b (~5,2 GB, uma única vez)..." -ForegroundColor Cyan
    & $ollama pull qwen3:8b
  }
} else { Write-Host "[2/3] Sem IA: o painel usa o banco fictício. Use -ComIA para ativar o Laboratório." }

Write-Host "[3/3] Painel em http://127.0.0.1:8000  (Ctrl+C para encerrar)" -ForegroundColor Green
Start-Job { Start-Sleep -Seconds 3; Start-Process "http://127.0.0.1:8000" } | Out-Null
Invoke-Uv run python scripts/serve.py
