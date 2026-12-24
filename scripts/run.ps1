# Start FreightIQ. Default: the web app + REST API on http://localhost:8600
#   .\scripts\run.ps1             web app (http://localhost:8600) and API docs (/docs)
#   .\scripts\run.ps1 -Streamlit  the Streamlit analyst app on http://localhost:8620 instead
param([switch]$Streamlit)
Set-Location (Split-Path $PSScriptRoot -Parent)
if ($Streamlit) {
    .\.venv\Scripts\python.exe -m streamlit run app\Home.py --server.port 8620
} else {
    Write-Host "FreightIQ web app: http://localhost:8600   API docs: http://localhost:8600/docs"
    .\.venv\Scripts\python.exe -m uvicorn freightiq.api.main:app --port 8600
}
