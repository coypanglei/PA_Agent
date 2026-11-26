# Optional: PA GUI auto-starts serve when mt5_execution.auto_start_serve_with_pa=true.
# Use this script only if you disabled auto-start or run serve without the GUI.
Set-Location $PSScriptRoot\..
python tools/pa_mt5_bridge.py serve --inbox-interval 2 --positions-interval 30
