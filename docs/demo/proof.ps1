# Set-up for docs/demo/proof.tape, run off screen: a throwaway hail home and two stand-in agents.
$repo = (Get-Location).Path
$demo = Join-Path $env:TEMP 'hail-proof-demo'
if (Test-Path $demo) { Remove-Item -Recurse -Force $demo }
$null = New-Item -ItemType Directory $demo
$env:HAIL_HOME = Join-Path $demo 'home'
$env:HAIL_CONFIG = Join-Path $demo 'agents.toml'
$python = ("$repo\.venv\Scripts\python.exe").Replace('\', '/')
$agent = ("$repo\docs\demo\agent.py").Replace('\', '/')
$toml = @"
[agents.scout]
preset = "command"
command = '"$python" "$agent" scout'

[agents.builder]
preset = "command"
command = '"$python" "$agent" builder'
"@
[IO.File]::WriteAllText($env:HAIL_CONFIG, $toml)
Set-Location $demo

function hail { & "$repo\.venv\Scripts\hail.exe" @args }

# Kills the worker of that one task, found by its id, and nothing else.
function Stop-Worker([string]$task) {
    Get-CimInstance Win32_Process |
        Where-Object { $_.CommandLine -like "*hail _task $task*" } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

function prompt { '> ' }
Clear-Host
