"""Run a JSON list of one-line commands through the local dashboard API."""
import json
import sys
import urllib.request

BASE = "http://127.0.0.1:8765"


def post(command: str):
    data = json.dumps({"command": command}).encode("utf-8")
    req = urllib.request.Request(
        BASE + "/api/command",
        data=data,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=120) as response:
        return json.loads(response.read().decode("utf-8"))


def main():
    commands = json.load(open(sys.argv[1], encoding="utf-8"))
    for command in commands:
        result = post(command)
        print(f"\n=== {command} [rc={result.get('exit_code')}] ===", flush=True)
        if result.get("output"):
            print(result["output"], flush=True)
        if result.get("error"):
            print(result["error"], flush=True)
        if not result.get("ok"):
            print("[REQUEST FAILED]", flush=True)


if __name__ == "__main__":
    main()
