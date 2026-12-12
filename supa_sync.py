"""Écrit les cours du robot dans Supabase (lines.data.price/priceDate et table quotes).
Secrets : SUPABASE_URL, SUPABASE_SERVICE_KEY. Sans eux, ne fait rien."""
import json, os, subprocess, sys, tempfile, urllib.request, urllib.error
URL, KEY = os.environ.get("SUPABASE_URL", "").rstrip("/"), os.environ.get("SUPABASE_SERVICE_KEY", "")
import datetime as _dt
def status(ok, msg):
    json.dump({"at": _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds"), "ok": ok, "msg": msg[:400],
               "url": URL.split("//")[-1][:12] + "…" if URL else "", "keyType": (KEY[:8] + "…") if KEY.startswith("sb_") else ("jwt" if KEY else "")},
              open("data/supa_status.json", "w"), ensure_ascii=False)
if not URL or not KEY:
    status(False, "secrets absents"); print("supa_sync : secrets absents, rien à faire"); sys.exit(0)
H = {"apikey": KEY, "Content-Type": "application/json"}
if not KEY.startswith("sb_"): H["Authorization"] = "Bearer " + KEY
def req(method, path, body=None, extra=None):
    r = urllib.request.Request(URL + "/rest/v1/" + path, method=method, headers={**H, **(extra or {})},
                               data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(r, timeout=30) as f:
            t = f.read(); return json.loads(t) if t else None
    except urllib.error.HTTPError as e:
        m = f"{method} {path.split('?')[0]} -> {e.code} {e.read()[:300]!r}"; print("supa_sync :", m); status(False, m); raise
    except Exception as e:
        status(False, f"{method} {path.split('?')[0]} -> {e!r}"); raise
rows = req("GET", "lines?select=id,member_id,data")
watch = req("GET", "watch?select=id,data")
byid = {r["id"]: r for r in rows}
src = [{"id": r["id"], "version": 0, "yf": r["data"].get("yf"), "yfFx": r["data"].get("yfFx"),
        "price": r["data"].get("price"), "priceDate": r["data"].get("priceDate")} for r in rows if r["data"].get("yf")]
src += [{"id": w["id"], "version": 0, "yf": w["data"].get("yf"), "watch": True} for w in watch if w["data"].get("yf")]
with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
    json.dump(src, f)
out = json.loads(subprocess.check_output([sys.executable, "app_sync.py", f.name]))
up = []
for u in out["lines"]:
    r = byid[u["id"]]; d = dict(r["data"]); d["price"], d["priceDate"] = u["price"], u["priceDate"]
    up.append({"id": r["id"], "member_id": r["member_id"], "data": d})
P = {"Prefer": "resolution=merge-duplicates,return=minimal"}
if up: req("POST", "lines?on_conflict=id", up, P)
q = [{"id": x["id"], "data": {k: v for k, v in x.items() if k != "id"}} for x in out["quotes"]]
if q: req("POST", "quotes?on_conflict=id", q, P)
status(True, f"{len(up)} lignes, {len(q)} historiques"); print(f"supa_sync : {len(up)} lignes, {len(q)} historiques")
