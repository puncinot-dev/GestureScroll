import subprocess
import sys
import unittest

PROBE = r"""
import socket, urllib.request
from gesturescroll import offline
offline.install()
results = []
for attempt in (
    lambda: socket.create_connection(("1.1.1.1", 80), timeout=2),
    lambda: socket.socket().connect(("1.1.1.1", 80)),
    lambda: socket.getaddrinfo("example.com", 80),
    lambda: urllib.request.urlopen("http://example.com", timeout=2),
):
    try:
        attempt(); results.append("CONNECTED")
    except offline.OfflineError:
        results.append("blocked")
    except Exception as e:
        results.append("blocked" if "offline" in str(e).lower() else "other:" + repr(e))
print(",".join(results))
"""


class OfflineTests(unittest.TestCase):
    def test_all_network_paths_blocked(self):
        out = subprocess.run([sys.executable, "-c", PROBE], capture_output=True, text=True, timeout=30)
        self.assertEqual(out.stdout.strip(), "blocked,blocked,blocked,blocked", out.stderr)


if __name__ == "__main__":
    unittest.main()
