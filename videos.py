import json, time, os, re, datetime as dt, urllib.request
os.makedirs("data", exist_ok=True)
from youtube_transcript_api import YouTubeTranscriptApi
def load_chans():
    """Chaînes : celles des Settings de l'app (copiées dans Supabase, meta/settings), sinon channels.json."""
    url, key = os.environ.get("SUPABASE_URL", "").rstrip("/"), os.environ.get("SUPABASE_SERVICE_KEY", "")
    if url and key:
        try:
            h = {"apikey": key}
            if not key.startswith("sb_"): h["Authorization"] = "Bearer " + key
            r = json.loads(urllib.request.urlopen(urllib.request.Request(url + "/rest/v1/meta?id=eq.settings&select=data", headers=h), timeout=20).read())
            out = []
            for c in (r[0]["data"].get("channels") or []) if r else []:
                m = re.search(r"youtube\.com/@([\w.-]+)", c.get("url", ""))
                if m and c.get("name"): out.append({"name": c["name"], "handle": m.group(1), "supadata": True})
            if out:
                print("chaînes depuis Supabase :", ", ".join(c["name"] for c in out)); return out
        except Exception as e:
            print("chaînes Supabase indisponibles :", e)
    return json.load(open("channels.json"))
chans = load_chans()
def sd_left():
    """Crédits Supadata restants (None si inconnu). Évite d'appeler l'API quand le quota est épuisé."""
    k = os.environ.get("SUPADATA_KEY")
    if not k: return None
    try:
        me = json.loads(urllib.request.urlopen(urllib.request.Request("https://api.supadata.ai/v1/me", headers={"x-api-key": k}), timeout=20).read())
        return (me.get("maxCredits") or 0) - (me.get("usedCredits") or 0)
    except Exception:
        return None
SD_LEFT = sd_left()
SD_MAX_RUN = 6
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None
def is_short(vid):
    """Règle : ne jamais analyser les Shorts. /shorts/ID répond 200 pour un Short et redirige sinon."""
    try:
        r = urllib.request.build_opener(_NoRedirect).open(urllib.request.Request(f"https://www.youtube.com/shorts/{vid}", method="HEAD", headers=ua), timeout=15)
        return r.status == 200
    except Exception:
        return False
recent = {}
try: old = json.load(open("data/videos.json"))
except Exception: old = {"videos": {}}
vids = old.get("videos", {})
ua = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36", "Accept-Language": "fr-FR,fr;q=0.9", "Cookie": "SOCS=CAI; CONSENT=YES+cb"}
for c in chans:
    try:
        html = urllib.request.urlopen(urllib.request.Request(f"https://www.youtube.com/@{c['handle']}", headers=ua), timeout=20).read().decode("utf8", "ignore")
        m = re.search(r'"(?:channelId|externalId)":"(UC[\w-]{22})"', html) or re.search(r'channel/(UC[\w-]{22})', html)
        if not m: raise ValueError("id de chaîne introuvable")
        cid = m.group(1)
        rss = urllib.request.urlopen(urllib.request.Request(f"https://www.youtube.com/feeds/videos.xml?channel_id={cid}", headers=ua), timeout=20).read().decode("utf8", "ignore")
    except Exception as e:
        print(c["name"], "erreur", e); continue
    lim30 = (dt.date.today() - dt.timedelta(days=30)).isoformat()
    recent[c["name"]] = sum(1 for p in re.findall(r"<published>(.*?)</published>", rss) if p[:10] >= lim30)
    for ent in re.findall(r"<entry>(.*?)</entry>", rss, re.S)[:5]:
        g = lambda p: (re.search(p, ent, re.S) or [None, ""])[1]
        vid, title, pub, desc = g(r"<yt:videoId>([\w-]+)</yt:videoId>"), g(r"<title>(.*?)</title>"), g(r"<published>(.*?)</published>"), g(r"<media:description>(.*?)</media:description>")
        if "/shorts/" in ent or is_short(vid):
            vids.pop(vid, None); continue
        if vid in vids and vids[vid].get("transcript"): continue
        item = vids.get(vid, {"channel": c["name"], "title": title, "date": pub[:10], "url": f"https://www.youtube.com/watch?v={vid}"})
        item["description"] = desc[:4000]
        try:
            tr = YouTubeTranscriptApi().fetch(vid, languages=["fr", "en"])
            item["transcript"] = " ".join(s.text for s in tr)[:60000]
        except Exception as e:
            item["error"] = str(e)[:120]
        sk = os.environ.get("SUPADATA_KEY")
        if not item.get("transcript") and sk and c.get("supadata") and (SD_LEFT is None or SD_LEFT > 0) and SD_MAX_RUN > 0 and pub[:10] >= (dt.date.today() - dt.timedelta(days=7)).isoformat() and item.get("supadataTries", 0) < 2:
            item["supadataTries"] = item.get("supadataTries", 0) + 1
            SD_MAX_RUN -= 1
            if SD_LEFT is not None: SD_LEFT -= 1
            try:
                r = urllib.request.Request(f"https://api.supadata.ai/v1/transcript?url=https://youtu.be/{vid}&lang=fr&text=true&mode=native", headers={"x-api-key": sk})
                d = json.loads(urllib.request.urlopen(r, timeout=90).read())
                jid = d.get("jobId")
                for _ in range(24 if jid else 0):
                    time.sleep(10)
                    d = json.loads(urllib.request.urlopen(urllib.request.Request(f"https://api.supadata.ai/v1/transcript/{jid}", headers={"x-api-key": sk}), timeout=60).read())
                    if d.get("status") in ("completed", None) and d.get("content"): break
                    if d.get("status") == "failed": break
                t = d.get("content")
                if isinstance(t, list): t = " ".join(x.get("text", "") for x in t)
                if t: item["transcript"] = t[:60000]; item["src"] = "supadata"; item.pop("error", None)
            except Exception as e:
                item["error"] = ("supadata " + str(e))[:160]
        vids[vid] = item
cut = (dt.date.today() - dt.timedelta(days=21)).isoformat()
vids = {k: v for k, v in vids.items() if v.get("date", "") >= cut}
json.dump({"updated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "videos": vids}, open("data/videos.json", "w"), ensure_ascii=False)
print(len(vids), "vidéos")
sd = {"at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "channels": [c["name"] for c in chans], "videos30d": recent,
      "supadata30d": {n: sum(1 for v in vids.values() if v.get("channel") == n and v.get("src") == "supadata") for n in recent}}
sk = os.environ.get("SUPADATA_KEY")
if sk:
    try:
        me = json.loads(urllib.request.urlopen(urllib.request.Request("https://api.supadata.ai/v1/me", headers={"x-api-key": sk}), timeout=20).read())
        sd.update({"plan": me.get("plan"), "maxCredits": me.get("maxCredits"), "usedCredits": me.get("usedCredits")})
    except Exception as e:
        sd["error"] = str(e)[:160]
json.dump(sd, open("data/supadata.json", "w"), ensure_ascii=False)
print("supadata :", sd.get("usedCredits"), "/", sd.get("maxCredits"))
