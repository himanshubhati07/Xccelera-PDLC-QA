# Double-click ya PowerShell me: .\start_studio.ps1
Set-Location $PSScriptRoot
Start-Process "http://localhost:8899"
& .\.venv\Scripts\python.exe studio\server.py
