"""Daily job: add up the anonymous brain choices (event "brain_choice", sent only by users who turned on
"Share anonymous counts") from PostHog and write brain_shared.json for the app to download.

Needs two repository secrets (Settings > Secrets and variables > Actions):
    POSTHOG_PERSONAL_API_KEY   a PostHog personal API key with "query:read" access
    POSTHOG_PROJECT_ID         the PostHog project number
Without them the job only says so and stops. Usage: python .github/scripts/brain_shared.py OUT.json"""
import json
import os
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from acs.brain.shared import aggregate, valid  # noqa: E402

HOST = os.environ.get("POSTHOG_API_HOST", "https://us.posthog.com")
QUERY = ("select properties.kind, properties.outcome, count() from events "
         "where event = 'brain_choice' and timestamp > now() - interval 90 day group by 1, 2")


def main(out):
    key, pid = os.environ.get("POSTHOG_PERSONAL_API_KEY"), os.environ.get("POSTHOG_PROJECT_ID")
    if not key or not pid:
        print("POSTHOG_PERSONAL_API_KEY / POSTHOG_PROJECT_ID not set: nothing to do")
        return 2
    body = json.dumps({"query": {"kind": "HogQLQuery", "query": QUERY}}).encode()
    req = urllib.request.Request("%s/api/projects/%s/query/" % (HOST, pid), data=body, method="POST",
                                 headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        rows = json.load(r).get("results") or []
    events = [{"kind": k, "outcome": o, "count": n} for k, o, n in rows]
    data = aggregate(events, version=int(time.time()))
    if not valid(data):
        print("aggregate failed validation")
        return 1
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=1, sort_keys=True)
    print("kinds:", len(data["kinds"]), "choices:", sum(v["n"] for v in data["kinds"].values()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "brain_shared.json"))
