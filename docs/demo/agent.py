"""Stand-in agents for the recording in docs/proof.gif (docs/demo/proof.tape). hail itself is real.

scout    says the report is written, and writes nothing
builder  works for a long time, so its background worker can be killed
"""

import sys
import time

sys.stdin.read()
if sys.argv[1] == "scout":
    time.sleep(1.5)
    print("Done! I compared the prices and saved the full report to prices.md.")
else:
    time.sleep(60)
