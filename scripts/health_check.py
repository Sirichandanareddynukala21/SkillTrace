"""Print the status of every service. Exits 1 if anything is down."""
import json
import os
import sys
import urllib.request

URL = f"http://localhost:{os.environ.get('BACKEND_PORT', '8010')}/api/health"


def main() -> int:
    try:
        with urllib.request.urlopen(URL, timeout=5) as res:
            services: dict[str, dict[str, str]] = json.load(res)
    except OSError:
        print(f"Backend is not reachable at {URL}. Start it with: make demo")
        return 1
    for name, info in services.items():
        print(f"{name:8} {info['status']:5} {info['detail']}")
    return 0 if all(s["status"] == "ok" for s in services.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
