"""Structured progress events; completed units only."""
import json


def progress(done, total, label):
    print("SKY_PROGRESS " + json.dumps(dict(done=done, total=total, label=label)), flush=True)


def parse_progress(line):
    if not line.startswith("SKY_PROGRESS "):
        return None
    try:
        p = json.loads(line[len("SKY_PROGRESS "):])
        done, total = p["done"], p["total"]
        if type(done) is not int or type(total) is not int or not 0 <= done <= total or total < 1:
            return None
        return dict(done=done, total=total, label=str(p["label"])[:200])
    except (ValueError, KeyError, TypeError):
        return None
