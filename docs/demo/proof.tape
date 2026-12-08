# The recording at the top of the README: hail is real, the two agents are stand-ins (docs/demo/agent.py).
# From the repo root, on Windows: uv sync, then vhs docs/demo/proof.tape   (needs ttyd and ffmpeg on PATH)
Output docs/proof.gif

Set Shell "powershell"
Set FontSize 28
Set Width 1400
Set Height 480
Set Padding 20
Set Theme "Catppuccin Mocha"
Set TypingSpeed 45ms

Hide
Type "Set-ExecutionPolicy -Scope Process Bypass -Force; . ./docs/demo/proof.ps1"
Enter
Sleep 4s
Show

Type "# 1. The agent says it is done. Is it?"
Enter
Sleep 900ms
Type 'hail scout --expect prices.md "Compare the prices, write the report"'
Sleep 500ms
Enter
Sleep 7s

Hide
Type "Clear-Host"
Enter
Sleep 500ms
Show

Type "# 2. A long job, and its worker gets killed."
Enter
Sleep 900ms
Type '$task = (hail send builder "Rebuild the index").Split()[0]'
Sleep 500ms
Enter
Sleep 4s
Type 'Stop-Worker $task'
Sleep 400ms
Enter
Sleep 4s
Type 'hail status $task'
Sleep 400ms
Enter
Sleep 6s
