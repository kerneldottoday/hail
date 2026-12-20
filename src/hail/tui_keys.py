"""The keys of `hail tui`: the few that matter where you are (bottom line), and all of them (`?`)."""

from __future__ import annotations

from rich.text import Text

Keys = tuple[tuple[str, str], ...]

HINTS: dict[str, Keys] = {
    "ask": (("↵", "Send"), ("↑", "Threads"), ("tab", "Switch"), ("F1", "Keys"), ("ctrl+q", "Quit")),
    "reply": (("↵", "Send"), ("↑↓", "Scroll"), ("esc", "Back"), ("F1", "Keys"), ("ctrl+q", "Quit")),
    "names": (("↑↓", "Choose"), ("↵", "Pick"), ("esc", "Close")),
    "search": (("↵", "Search"), ("esc", "Cancel")),
    "rail": (("↑↓", "Choose"), ("↵", "Write"), ("→", "Threads"), ("/", "Search"), ("?", "Keys"), ("q", "Quit")),
    "list": (("↑↓", "Move"), ("↵", "Open"), ("←", "Agents"), ("/", "Search"), ("?", "Keys"), ("q", "Quit")),
    "log": (("↑↓", "Scroll"), ("r", "Reply"), ("s", "Stop"), ("esc", "Back"), ("?", "Keys"), ("q", "Quit")),
    "agents": (("esc", "Back"), ("?", "Keys"), ("q", "Quit")),
}

HELP: tuple[tuple[str, Keys], ...] = (
    (
        "Move",
        (
            ("↑ ↓ ← →", "Move (also h j k l)"),
            ("↵", "Open, send"),
            ("tab", "Next zone"),
            ("esc", "Back"),
            ("q, ctrl+q", "Quit"),
        ),
    ),
    (
        "Write",
        (
            ("n", "New message"),
            ("r", "Reply in the thread"),
            ("@", "Pick another agent"),
        ),
    ),
    (
        "Threads",
        (
            ("/", "Search (empty = everything)"),
            ("s", "Stop or resume"),
            ("a", "Agents in detail"),
            ("g", "Refresh now"),
            ("mouse", "Select text, ctrl+c copies it"),
        ),
    ),
    (
        "Marks",
        (
            ("⟳", "Running"),
            ("✓", "Answered"),
            ("✗", "Failed"),
            ("?", "Uncertain: may have been done"),
            ("● left", "Not read yet"),
            ("● agent", "Green reachable, red not"),
        ),
    ),
)


def hint_line(context: str) -> Text:
    line = Text(no_wrap=True, overflow="ellipsis")
    for key, label in HINTS[context]:
        line.append("   " if line else "").append(key, "bold cyan").append(f" {label}", "dim")
    return line


def help_text() -> Text:
    out = Text()
    for title, keys in HELP:
        out.append(("\n" if out else "") + title + "\n", "bold")
        for key, label in keys:
            out.append(f"  {key:<11}", "cyan").append(f"{label}\n", "dim")
    return out.append("\nesc closes", "dim")
