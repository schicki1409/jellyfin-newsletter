#!/usr/bin/env python3
"""Jellyfin-Newsletter: schickt per SMTP eine HTML-Mail mit Postern zu neuen Filmen und Serien."""
import base64
import datetime as dt
import html
import json
import os
import smtplib
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict
from email.message import EmailMessage
from email.utils import make_msgid


def env(key, default=None, required=False):
    value = os.environ.get(key, default)
    if required and not value:
        sys.exit(f"Fehlende Umgebungsvariable: {key}")
    return value


JF = env("JELLYFIN_URL", required=True).rstrip("/")
API_KEY = env("JELLYFIN_API_KEY", required=True).strip()
PUBLIC_URL = env("JELLYFIN_PUBLIC_URL", "").rstrip("/")
DAYS = int(env("DAYS", "7"))
MAX_ITEMS = int(env("MAX_ITEMS", "40"))
SUBJECT = env("MAIL_SUBJECT", "Neu auf Jellyfin")
SMTP_HOST = env("SMTP_HOST", required=True)
SMTP_PORT = int(env("SMTP_PORT", "587"))
SMTP_USER = env("SMTP_USER", "")
SMTP_PASS = env("SMTP_PASS", "")
SMTP_SECURITY = env("SMTP_SECURITY", "starttls").lower()  # starttls | ssl | none
MAIL_FROM = env("MAIL_FROM", required=True)
MAIL_TO = [a.strip() for a in env("MAIL_TO", required=True).split(",") if a.strip()]
SEND_WEEKDAY = int(env("SEND_WEEKDAY", "5"))  # 0=Mo ... 6=So
SEND_HOUR = int(env("SEND_HOUR", "13"))
RUN_ONCE = env("RUN_ONCE", "false").lower() == "true"
PREVIEW_PATH = env("PREVIEW_PATH", "")  # wenn gesetzt: HTML-Vorschau schreiben, nichts senden
HISTORY_PATH = env("HISTORY_PATH", "newsletter-history.json")
SPLASHSCREEN_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "splashscreen.png")


class History:
    def __init__(self, path):
        self.path = os.fspath(path) if path else ""
        self.sent = set()
        if not self.path:
            return
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError("invalid history format")
            sent = data.get("sent", [])
            if not isinstance(sent, list) or not all(isinstance(item, str) for item in sent):
                raise ValueError("invalid history format")
            self.sent = set(sent)
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as exc:
            raise SystemExit(f"Historie unter {self.path} nicht lesbar: {exc}")

    def contains(self, kind, item_id):
        return f"{kind}:{item_id}" in self.sent

    def add(self, kind, item_id):
        self.sent.add(f"{kind}:{item_id}")

    def save(self):
        if not self.path:
            return
        directory = os.path.dirname(self.path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        temp_path = f"{self.path}.tmp"
        with open(temp_path, "w", encoding="utf-8") as f:
            json.dump({"version": 1, "sent": sorted(self.sent)}, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(temp_path, self.path)


def jf(path, params=None, raw=False):
    params = dict(params or {})
    query = urllib.parse.urlencode(params)
    url = f"{JF}{path}" + (f"?{query}" if query else "")
    req = urllib.request.Request(url, headers={"X-Emby-Token": API_KEY, "Authorization": f'MediaBrowser Token="{API_KEY}"'})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = resp.read()
    return data if raw else json.loads(data)


def parse_date(value):
    return dt.datetime.strptime(value[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=dt.timezone.utc)


def poster(item_id):
    try:
        return jf(f"/Items/{item_id}/Images/Primary", {"maxWidth": "300", "quality": "80", "format": "Jpg"}, raw=True)
    except Exception:
        return None


def image_subtype(data):
    return "png" if data.startswith(b"\x89PNG\r\n\x1a\n") else "jpeg"


def load_banner(images):
    if not os.path.isfile(SPLASHSCREEN_PATH):
        return ""
    try:
        with open(SPLASHSCREEN_PATH, "rb") as f:
            data = f.read()
    except OSError as exc:
        print(f"Banner konnte nicht gelesen werden: {exc}", file=sys.stderr)
        return ""
    if image_subtype(data) != "png":
        print("Banner ist kein PNG und wird übersprungen.", file=sys.stderr)
        return ""
    cid = make_msgid(domain="jellyfin")
    images[cid] = data
    return (
        f'<tr><td style="padding:0 0 18px">'
        f'<img src="cid:{cid[1:-1]}" width="592" alt="Newsletter banner" '
        f'style="display:block;width:100%;max-width:592px;height:auto;border-radius:8px">'
        f'</td></tr>'
    )


def fetch_new(history):
    since = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=DAYS)
    res = jf("/Items", {
        "Recursive": "true",
        "IncludeItemTypes": "Movie,Episode",
        "SortBy": "DateCreated",
        "SortOrder": "Descending",
        "Limit": "1000",
        "Fields": "Overview,DateCreated,Genres,CommunityRating,ProviderIds,ProductionYear",
    })
    movies, shows = [], OrderedDict()
    for it in res.get("Items", []):
        if parse_date(it["DateCreated"]) < since:
            break
        item_id = it["Id"]
        if it["Type"] == "Movie":
            if not history.contains("movie", item_id):
                movies.append(it)
        elif it["Type"] == "Episode" and it.get("SeriesId"):
            if history.contains("episode", item_id):
                continue
            entry = shows.setdefault(it["SeriesId"], {"name": it.get("SeriesName", "?"), "eps": [], "ids": []})
            entry["eps"].append((it.get("ParentIndexNumber") or 0, it.get("IndexNumber") or 0))
            entry["ids"].append(item_id)
    if shows:
        details = jf("/Items", {
            "Ids": ",".join(shows),
            "Fields": "Overview,Genres,CommunityRating,ProviderIds,ProductionYear",
        })
        for s in details.get("Items", []):
            shows[s["Id"]]["item"] = s
    return movies, shows


def ranges(numbers):
    numbers = sorted(set(numbers))
    out, start, prev = [], None, None
    for n in numbers:
        if start is None:
            start = prev = n
        elif n == prev + 1:
            prev = n
        else:
            out.append((start, prev))
            start = prev = n
    if start is not None:
        out.append((start, prev))
    return ", ".join(f"E{a}" if a == b else f"E{a}–E{b}" for a, b in out)


def episode_summary(eps):
    seasons = OrderedDict()
    for s, e in sorted(eps):
        seasons.setdefault(s, []).append(e)
    return " · ".join(f"S{s}: {ranges(es)}" for s, es in seasons.items())


def meta_line(item):
    parts = []
    if item.get("ProductionYear"):
        parts.append(str(item["ProductionYear"]))
    if item.get("Genres"):
        parts.append(", ".join(item["Genres"][:3]))
    if item.get("CommunityRating"):
        parts.append(f"★ {item['CommunityRating']:.1f}")
    return " · ".join(parts)


def links(item):
    out = []
    imdb = (item.get("ProviderIds") or {}).get("Imdb")
    if imdb:
        out.append(f'<a href="https://www.imdb.com/title/{html.escape(imdb)}/" style="color:#7aa2ff">IMDb</a>')
    if PUBLIC_URL:
        url = f"{PUBLIC_URL}/web/index.html#!/details?id={item['Id']}"
        out.append(f'<a href="{html.escape(url)}" style="color:#7aa2ff">Auf Jellyfin ansehen</a>')
    return " · ".join(out)


def card(item, title, subtitle, cid):
    overview = (item.get("Overview") or "").strip()
    if len(overview) > 280:
        overview = overview[:277].rsplit(" ", 1)[0] + "…"
    img = (f'<img src="cid:{cid}" width="110" alt="" style="display:block;border-radius:6px">'
           if cid else "")
    return f"""
<tr><td style="padding:12px 0;border-bottom:1px solid #2a2f3a">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>
<td width="126" valign="top">{img}</td>
<td valign="top" style="font-family:Arial,sans-serif;color:#d8dce6">
<div style="font-size:17px;font-weight:bold;color:#fff">{html.escape(title)}</div>
<div style="font-size:12px;color:#9aa3b5;margin:2px 0 6px">{html.escape(subtitle)}</div>
<div style="font-size:13px;line-height:1.45">{html.escape(overview)}</div>
<div style="font-size:12px;margin-top:8px">{links(item)}</div>
</td></tr></table></td></tr>"""


def build(history):
    movies, shows = fetch_new(history)
    entries = []  # (section, item, title, subtitle, history keys)
    for m in movies:
        entries.append(("Neue Filme", m, m["Name"], meta_line(m), [("movie", m["Id"])]))
    for sid, s in shows.items():
        item = s.get("item")
        if not item:
            continue
        sub = episode_summary(s["eps"])
        if meta_line(item):
            sub += " | " + meta_line(item)
        keys = [("episode", episode_id) for episode_id in s["ids"]]
        entries.append(("Neue Serien & Folgen", item, s["name"], sub, keys))
    entries = entries[:MAX_ITEMS]
    if not entries:
        return None

    images, body, plain, section = {}, [], [], None
    for sec, item, title, sub, _ in entries:
        if sec != section:
            section = sec
            body.append(f'<tr><td style="padding:18px 0 4px;font-family:Arial,sans-serif;'
                        f'font-size:20px;color:#fff;font-weight:bold">{html.escape(sec)}</td></tr>')
            plain.append(f"\n== {sec} ==")
        data = poster(item["Id"])
        cid = None
        if data:
            cid = make_msgid(domain="jellyfin")
            images[cid] = data
        body.append(card(item, title, sub, cid[1:-1] if cid else None))
        plain.append(f"- {title} ({sub})")

    banner_html = load_banner(images)
    today = dt.date.today().strftime("%d.%m.%Y")
    page = f"""<!doctype html><html><body style="margin:0;background:#12141a">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#12141a"><tr><td align="center">
<table role="presentation" width="640" cellpadding="0" cellspacing="0" style="max-width:640px;width:100%;padding:24px">
{banner_html}
<tr><td style="font-family:Arial,sans-serif;font-size:26px;color:#fff;font-weight:bold">{html.escape(SUBJECT)}</td></tr>
<tr><td style="font-family:Arial,sans-serif;font-size:13px;color:#9aa3b5;padding-bottom:8px">Neuzugänge der letzten {DAYS} Tage · {today}</td></tr>
{''.join(body)}
</table></td></tr></table></body></html>"""
    history_keys = [key for entry in entries for key in entry[4]]
    return page, "\n".join(plain), images, history_keys


def write_preview(page, images):
    for cid, data in images.items():
        uri = f"data:image/{image_subtype(data)};base64," + base64.b64encode(data).decode()
        page = page.replace(f"cid:{cid[1:-1]}", uri)
    with open(PREVIEW_PATH, "w", encoding="utf-8") as f:
        f.write(page)
    print(f"Vorschau geschrieben: {PREVIEW_PATH}")


def send(page, plain, images):
    msg = EmailMessage()
    msg["Subject"] = f"{SUBJECT} – {dt.date.today().strftime('%d.%m.%Y')}"
    msg["From"] = MAIL_FROM
    msg["To"] = MAIL_FROM  # Empfänger gehen als BCC (nur im Umschlag)
    msg.set_content(plain)
    msg.add_alternative(page, subtype="html")
    html_part = msg.get_payload()[1]
    for cid, data in images.items():
        html_part.add_related(data, maintype="image", subtype=image_subtype(data), cid=cid)

    ctx = ssl.create_default_context()
    if SMTP_SECURITY == "ssl":
        server = smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, context=ctx, timeout=30)
    else:
        server = smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30)
        if SMTP_SECURITY == "starttls":
            server.starttls(context=ctx)
    with server:
        if SMTP_USER:
            server.login(SMTP_USER, SMTP_PASS)
        server.send_message(msg, to_addrs=MAIL_TO)
    print(f"Newsletter an {len(MAIL_TO)} Empfänger gesendet.")


def preflight():
    try:
        info = jf("/System/Info")
    except urllib.error.HTTPError as exc:
        hint = " -> API-Key ungültig oder gelöscht." if exc.code == 401 else ""
        sys.exit(f"Jellyfin antwortet mit HTTP {exc.code} auf {JF}{hint}")
    except Exception as exc:
        sys.exit(f"Jellyfin unter {JF} nicht erreichbar: {exc}")
    print(f"Verbunden mit Jellyfin {info.get('Version', '?')} ({info.get('ServerName', '?')})")


def run():
    history = History(HISTORY_PATH)
    preflight()
    result = build(history)
    if result is None:
        print("Keine neuen Neuzugänge – keine Mail.")
        return
    page, plain, images, history_keys = result
    if PREVIEW_PATH:
        write_preview(page, images)
    else:
        send(page, plain, images)
        for kind, item_id in history_keys:
            history.add(kind, item_id)
        history.save()
        print(f"Historie aktualisiert: {len(history_keys)} Einträge.")


def next_run():
    now = dt.datetime.now()
    target = now.replace(hour=SEND_HOUR, minute=0, second=0, microsecond=0)
    target += dt.timedelta(days=(SEND_WEEKDAY - now.weekday()) % 7)
    if target <= now:
        target += dt.timedelta(days=7)
    return target


if __name__ == "__main__":
    if RUN_ONCE or PREVIEW_PATH:
        run()
    else:
        while True:
            target = next_run()
            print(f"Nächster Versand: {target:%a %d.%m.%Y %H:%M}")
            time.sleep(max(1, (target - dt.datetime.now()).total_seconds()))
            try:
                run()
            except Exception as exc:
                print(f"Fehler: {exc}", file=sys.stderr)
            time.sleep(60)
