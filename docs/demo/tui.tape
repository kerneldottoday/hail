# `hail tui` demo, recorded with vhs (https://github.com/charmbracelet/vhs) on a made-up journal.
# From the repo root: vhs docs/demo/tui.tape   (needs uv, ttyd and ffmpeg on PATH)
Output docs/tui.gif
Require uv

Set Shell "powershell"
Set FontSize 16
Set Width 1400
Set Height 640
Set Padding 12
# hail takes the colours of the terminal: these
Set Theme { "name": "demo", "background": "#1E1E1E", "foreground": "#FFFFFF", "cursor": "#D4D4D4", "selection": "#3A3550", "black": "#1E1E1E", "red": "#E06C75", "green": "#73B75C", "yellow": "#B5B35D", "blue": "#61AFEF", "magenta": "#C95CD2", "cyan": "#70B9C5", "white": "#D4D4D4", "brightBlack": "#5C6370", "brightRed": "#F28B94", "brightGreen": "#B5E08F", "brightYellow": "#F2D394", "brightBlue": "#82C4FF", "brightMagenta": "#D7AEFB", "brightCyan": "#7FD3DE", "brightWhite": "#FFFFFF" }
Set TypingSpeed 60ms

# throwaway home with a fictional journal; `hail` runs this checkout
Hide
Type "$d = Join-Path $env:TEMP 'hail-demo'; if (Test-Path $d) { Remove-Item -Recurse -Force $d }; $null = New-Item -ItemType Directory $d"
Enter
Type "$env:HAIL_HOME = Join-Path $d 'home'; $env:HAIL_CONFIG = Join-Path $d 'agents.toml'; uv run -q python docs/demo/seed.py"
Enter
Type "function hail { uv run -q hail @args }; Clear-Host"
Enter
Sleep 6s
Show

Type "hail tui"
Sleep 400ms
Enter
Sleep 4s

# write to the agent named on the box: a stand-in answers (docs/demo/agent.py), hail is real
Type "how much disk space is left?"
Sleep 600ms
Enter
Sleep 6.5s

# the answer is there: open the thread, start a reply, leave it (nothing more is sent)
Down
Sleep 700ms
Enter
Sleep 2.5s
Type "delete the 4 oldest"
Sleep 1.2s
Ctrl+U
Escape
Sleep 1.2s

# the left column: one agent, then what is to check
Left
Sleep 600ms
Down
Sleep 900ms
Down
Sleep 900ms
Down
Sleep 900ms
Down
Sleep 1.8s

# another agent, without leaving the box
Escape
Sleep 400ms
Type "n"
Sleep 400ms
Type "@"
Sleep 1s
Down
Sleep 500ms
Down
Sleep 700ms
Enter
Sleep 400ms
Type "is the backup done?"
Sleep 2s
Ctrl+U
Sleep 600ms
