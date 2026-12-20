"""Stand-in agents for the recordings docs/proof.gif and docs/tui.gif (docs/demo/*.tape). hail itself is real.

scout    says the report is written, and writes nothing
builder  works for a long time, so its background worker can be killed
hermes   answers the question asked in the `hail tui` recording
"""

import sys
import time

sys.stdin.read()
if sys.argv[1] == "scout":
    time.sleep(1.5)
    print("Done! I compared the prices and saved the full report to prices.md.")
elif sys.argv[1] == "hermes":
    time.sleep(2.5)
    print("61% used on /, 38 GB free.\nThe biggest folder is the old backups: 22 GB, 4 of them can go.")
else:
    time.sleep(60)
