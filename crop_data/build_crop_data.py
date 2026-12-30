#!/usr/bin/env python3
"""Builds data/crop/crop_weekly.json from USDA NASS Quick Stats (weekly national Crop Progress:
planting and growth-stage progress, and crop condition) for the Crop Progress page.
Public USDA data only. The NASS API key is read ONLY from the NASS_API_KEY environment variable
(GitHub Actions secret) and is never printed or written. No custom request headers are sent."""
import argparse, datetime as dt, json, os, sys, time, urllib.error, urllib.parse, urllib.request
from zoneinfo import ZoneInfo

API = "https://quickstats.nass.usda.gov/api/api_GET/"
START_YEAR = 2000
CLASSES = ["excellent", "good", "fair", "poor", "very_poor"]
# key, name, Quick Stats commodity, short_desc prefixes accepted, stage order, required
CROPS = [
    ("corn", "Corn", "CORN", ["CORN - ", "CORN, GRAIN - "], ["planted", "emerged", "silking", "dough", "dented", "mature", "harvested"], True),
    ("soybeans", "Soybeans", "SOYBEANS", ["SOYBEANS - "], ["planted", "emerged", "blooming", "setting pods", "dropping leaves", "harvested"], True),
    ("winter_wheat", "Winter wheat", "WHEAT", ["WHEAT, WINTER - "], ["planted", "emerged", "headed", "harvested"], False),
    ("spring_wheat", "Spring wheat", "WHEAT", ["WHEAT, SPRING, (EXCL DURUM) - "], ["planted", "emerged", "headed", "harvested"], False),
    ("cotton", "Cotton", "COTTON", ["COTTON - ", "COTTON, UPLAND - "], ["planted", "squaring", "setting bolls", "bolls opening", "harvested"], False),
    ("sorghum", "Sorghum", "SORGHUM", ["SORGHUM - ", "SORGHUM, GRAIN - "], ["planted", "headed", "coloring", "mature", "harvested"], False),
]
TZ = ZoneInfo("America/Chicago")


class Fail(Exception):
    pass


def log(m):
    print(m, flush=True)


def fetch_rows(commodity, stat, key, api_dir):
    if api_dir:
        p = os.path.join(api_dir, f"QS_{commodity}_{stat}.json")
        if not os.path.exists(p):
            raise Fail(f"missing test file {p}")
        return json.load(open(p))["data"]
    q = {"key": key, "source_desc": "SURVEY", "sector_desc": "CROPS", "commodity_desc": commodity,
         "statisticcat_desc": stat, "agg_level_desc": "NATIONAL", "freq_desc": "WEEKLY",
         "year__GE": str(START_YEAR), "format": "JSON"}
    url = API + "?" + urllib.parse.urlencode(q)
    last = None
    for i in range(4):
        log(f"request: {commodity} {stat} (try {i + 1})")
        try:
            with urllib.request.urlopen(urllib.request.Request(url), timeout=120) as r:   # no custom headers
                return json.loads(r.read().decode("utf-8", "replace"))["data"]
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode("utf-8", "replace")[:200]
            except Exception:
                pass
            if e.code == 400 and "no data" in body.lower():
                return []
            last = f"HTTP {e.code} {body}".replace(key, "[key]")
        except Exception as e:
            last = str(e).replace(key, "[key]")
        time.sleep(8 * (i + 1))
    raise Fail(f"{commodity} {stat}: download failed: {last}")


def num(v):
    try:
        x = float(str(v).replace(",", "").strip())
        return x if 0 <= x <= 100 else None
    except ValueError:
        return None


def build(key, api_dir, warnings, used):
    crops = {}
    for ck, name, com, prefixes, order, required in CROPS:
        out = {"name": name, "progress": {}, "condition": None}
        try:
            prog = fetch_rows(com, "PROGRESS", key, api_dir)
            cond = fetch_rows(com, "CONDITION", key, api_dir)
        except Fail as e:
            if required:
                raise
            warnings.append(f"{ck}: skipped ({e})")
            continue
        stages = {}
        for r in prog:
            sd = (r.get("short_desc") or "").upper()
            if not any(sd.startswith(p) for p in prefixes) or "SILAGE" in sd or "ORGANIC" in sd or ", MEASURED IN PCT " not in sd:
                continue
            st = sd.split(", MEASURED IN PCT ", 1)[1].strip().lower()
            v, d = num(r.get("Value")), r.get("week_ending")
            if v is None or not d:
                continue
            stages.setdefault(st, {})[d] = v
            used.setdefault(ck, set()).add(sd)
        for st in sorted(stages, key=lambda s: (order.index(s) if s in order else 99, s)):
            ds = sorted(stages[st])
            out["progress"][st] = {"label": st.capitalize(), "dates": ds, "vals": [stages[st][d] for d in ds]}
        cls = {c: {} for c in CLASSES}
        for r in cond:
            sd = (r.get("short_desc") or "").upper()
            if not any(sd.startswith(p) for p in prefixes) or "SILAGE" in sd or "ORGANIC" in sd or ", MEASURED IN PCT " not in sd:
                continue
            c = sd.split(", MEASURED IN PCT ", 1)[1].strip().lower().replace(" ", "_")
            v, d = num(r.get("Value")), r.get("week_ending")
            if c in cls and v is not None and d:
                cls[c][d] = v
                used.setdefault(ck, set()).add(sd)
        dates = sorted(d for d in cls["excellent"] if all(d in cls[c] for c in CLASSES))
        good = []
        for d in dates:
            tot = sum(cls[c][d] for c in CLASSES)
            if abs(tot - 100) > 1.5:
                warnings.append(f"{ck} condition {d}: classes add to {tot}, week dropped")
            else:
                good.append(d)
        if good:
            out["condition"] = {"dates": good}
            for c in CLASSES:
                out["condition"][c] = [cls[c][d] for d in good]
        if required and (not out["progress"].get("planted") or not out["condition"]):
            raise Fail(f"{ck}: planted progress or condition missing")
        if not out["progress"] and not out["condition"]:
            warnings.append(f"{ck}: no data found")
            continue
        for st, s in out["progress"].items():
            for i in range(1, len(s["dates"])):
                a, b = dt.date.fromisoformat(s["dates"][i - 1]), dt.date.fromisoformat(s["dates"][i])
                if a.year == b.year and (b - a).days not in (7, 14) and (b - a).days < 21:
                    warnings.append(f"{ck} {st}: gap of {(b - a).days} days before {s['dates'][i]}")
                if a.year == b.year and s["vals"][i] < s["vals"][i - 1] - 1:
                    warnings.append(f"{ck} {st}: value fell {s['vals'][i - 1]} to {s['vals'][i]} at {s['dates'][i]}")
        crops[ck] = out
    return crops


def latest(crops):
    m = ""
    for c in crops.values():
        for s in c["progress"].values():
            m = max(m, s["dates"][-1])
        if c["condition"]:
            m = max(m, c["condition"]["dates"][-1])
    return m


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/crop")
    ap.add_argument("--api-dir", default=None)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    key = os.environ.get("NASS_API_KEY", "")
    if not key and not a.api_dir:
        raise SystemExit("NASS_API_KEY is not set (add it as a GitHub Actions secret)")
    warnings, used = [], {}
    try:
        crops = build(key, a.api_dir, warnings, used)
    except Fail as e:
        raise SystemExit(f"STOPPED, nothing written: {e}")
    fp = os.path.join(a.out, "crop_weekly.json")
    old = json.load(open(fp)) if os.path.exists(fp) else None
    new_latest = latest(crops)
    if old and new_latest < latest(old["crops"]):
        raise SystemExit(f"STOPPED, nothing written: newest week {new_latest} is older than the published {latest(old['crops'])}")
    if old and old["crops"] == crops and not a.force:
        log("nothing new")
        return
    now = dt.datetime.now(TZ).replace(microsecond=0).isoformat()
    os.makedirs(a.out, exist_ok=True)
    doc = {"updated": now, "updated_zone": "America/Chicago", "source": "USDA National Agricultural Statistics Service, Crop Progress", "crops": crops}
    with open(fp, "w") as f:
        json.dump(doc, f, separators=(",", ":"))
    status = {"updated": now, "latest_week_ending": new_latest,
              "per_crop_latest": {k: max([s["dates"][-1] for s in c["progress"].values()] + ([c["condition"]["dates"][-1]] if c["condition"] else [])) for k, c in crops.items()},
              "matched_short_desc": {k: sorted(v) for k, v in used.items()}, "warnings": warnings}
    with open(os.path.join(a.out, "crop_status.json"), "w") as f:
        json.dump(status, f, indent=1)
    log(f"published {len(crops)} crops; latest week ending {new_latest}; warnings: {len(warnings)}")
    for w in warnings[:40]:
        log("warning: " + w)


if __name__ == "__main__":
    main()
