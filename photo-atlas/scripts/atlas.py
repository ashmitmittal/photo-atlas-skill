#!/usr/bin/env python3
import argparse, base64, gzip, hashlib, json, math, os, random, re, shutil, socket, struct, subprocess, sys, tempfile, time, urllib.parse, urllib.request
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
ASSETS = os.path.join(SKILL, "assets")
IMAGE_EXT = {".jpg", ".jpeg", ".heic", ".heif", ".png", ".dng", ".tif", ".tiff", ".webp"}
VIDEO_EXT = {".mov", ".mp4", ".m4v", ".3gp"}
HOME_R = 40
AIR_ALT = 6200


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def die(msg):
    log("ERROR: " + msg)
    sys.exit(1)


def hav(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371.0088 * 2 * math.asin(math.sqrt(min(1, h)))


def load_json(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))


class Work:
    def __init__(self, path):
        self.dir = os.path.abspath(os.path.expanduser(path))
        os.makedirs(self.dir, exist_ok=True)

    def p(self, *names):
        return os.path.join(self.dir, *names)


def media_files(folder):
    found, sidecars = [], {}
    for root, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if not d.startswith(".") and not d.endswith((".photoslibrary", ".app"))]
        for name in files:
            if name.startswith("."):
                continue
            ext = os.path.splitext(name)[1].lower()
            full = os.path.join(root, name)
            if ext == ".json":
                sidecars[full] = True
            elif ext in IMAGE_EXT or ext in VIDEO_EXT:
                found.append(full)
    return sorted(found), sidecars


def find_sidecar(path, sidecars):
    base = path
    for cand in (base + ".json", base + ".supplemental-metadata.json", os.path.splitext(base)[0] + ".json"):
        if cand in sidecars:
            return cand
    root = os.path.dirname(path)
    stem = os.path.basename(path)
    for cand in sidecars:
        if os.path.dirname(cand) == root and os.path.basename(cand).startswith(stem[:40]) and ".json" in cand:
            return cand
    return None


def reader_exiftool(paths):
    exe = shutil.which("exiftool")
    if not exe:
        return None
    out = []
    with tempfile.NamedTemporaryFile("w", delete=False, suffix=".txt") as f:
        f.write("\n".join(paths))
        lst = f.name
    try:
        raw = subprocess.run([exe, "-j", "-n", "-q", "-q", "-GPSLatitude", "-GPSLongitude", "-GPSAltitude", "-DateTimeOriginal", "-OffsetTimeOriginal",
                              "-CreationDate", "-CreateDate", "-Make", "-Model", "-ImageWidth", "-ImageHeight", "-UserComment", "-@", lst],
                             capture_output=True, text=True, timeout=3600).stdout
        for d in json.loads(raw or "[]"):
            item = {"path": d.get("SourceFile"), "kind": "video" if os.path.splitext(d.get("SourceFile", ""))[1].lower() in VIDEO_EXT else "image"}
            if isinstance(d.get("GPSLatitude"), (int, float)) and isinstance(d.get("GPSLongitude"), (int, float)):
                item["lat"], item["lon"] = d["GPSLatitude"], d["GPSLongitude"]
                if isinstance(d.get("GPSAltitude"), (int, float)):
                    item["alt"] = d["GPSAltitude"]
            if d.get("CreationDate"):
                item["iso"] = str(d["CreationDate"])
            date = d.get("DateTimeOriginal") or d.get("CreateDate")
            if date:
                item["date"] = str(date)
            if d.get("OffsetTimeOriginal"):
                item["offset"] = str(d["OffsetTimeOriginal"])
            for k, v in (("Make", "make"), ("Model", "model"), ("UserComment", "comment")):
                if d.get(k):
                    item[v] = str(d[k])
            item["w"], item["h"] = d.get("ImageWidth") or 0, d.get("ImageHeight") or 0
            out.append(item)
    except Exception as e:
        log(f"  exiftool failed ({str(e)[:80]}), trying another reader")
        return None
    finally:
        os.unlink(lst)
    return out


def reader_swift(paths, work):
    if sys.platform != "darwin" or not shutil.which("swiftc"):
        return None
    src = os.path.join(HERE, "readmeta.swift")
    exe = work.p(".bin", "readmeta")
    if not os.path.exists(exe) or os.path.getmtime(exe) < os.path.getmtime(src):
        os.makedirs(os.path.dirname(exe), exist_ok=True)
        log("  preparing the photo reader (one time, a few seconds)...")
        r = subprocess.run(["swiftc", "-O", src, "-o", exe], capture_output=True, text=True)
        if r.returncode != 0:
            log("  could not build the photo reader: " + r.stderr[-300:])
            return None
    r = subprocess.run([exe], input="\n".join(paths) + "\n", capture_output=True, text=True, timeout=3600)
    out = []
    for line in r.stdout.splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def jpeg_exif(path):
    item = {"path": path, "kind": "image"}
    try:
        with open(path, "rb") as f:
            data = f.read(256 * 1024)
    except OSError:
        item["error"] = "unreadable"
        return item
    if data[:2] != b"\xff\xd8":
        return item
    i = 2
    while i + 4 < len(data):
        if data[i] != 0xFF:
            break
        marker, ln = data[i + 1], struct.unpack(">H", data[i + 2:i + 4])[0]
        if marker == 0xE1 and data[i + 4:i + 10] == b"Exif\x00\x00":
            parse_tiff(data[i + 10:i + 2 + ln], item)
            break
        i += 2 + ln
    return item


def parse_tiff(t, item):
    if len(t) < 8:
        return
    e = "<" if t[:2] == b"II" else ">"

    def u16(o):
        return struct.unpack(e + "H", t[o:o + 2])[0]

    def u32(o):
        return struct.unpack(e + "I", t[o:o + 4])[0]

    def ifd(off):
        out = {}
        if off <= 0 or off + 2 > len(t):
            return out
        for k in range(u16(off)):
            p = off + 2 + 12 * k
            if p + 12 > len(t):
                break
            tag, typ, cnt = u16(p), u16(p + 2), u32(p + 4)
            size = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 10: 8}.get(typ, 1) * cnt
            vo = p + 8 if size <= 4 else u32(p + 8)
            if vo + size > len(t):
                continue
            if typ == 2:
                out[tag] = t[vo:vo + cnt].split(b"\x00")[0].decode("ascii", "ignore")
            elif typ == 3:
                out[tag] = u16(vo)
            elif typ == 4:
                out[tag] = u32(vo)
            elif typ in (5, 10):
                out[tag] = [u32(vo + 8 * j) / max(1, u32(vo + 8 * j + 4)) for j in range(cnt)]
            elif typ == 1:
                out[tag] = t[vo]
        return out

    ifd0 = ifd(u32(4))
    exif = ifd(ifd0.get(0x8769, 0))
    gps = ifd(ifd0.get(0x8825, 0))
    if 2 in gps and 4 in gps:
        lat = sum(v / 60 ** k for k, v in enumerate(gps[2]))
        lon = sum(v / 60 ** k for k, v in enumerate(gps[4]))
        item["lat"] = -lat if gps.get(1) == "S" else lat
        item["lon"] = -lon if gps.get(3) == "W" else lon
        if 6 in gps:
            item["alt"] = gps[6][0] * (-1 if gps.get(5) == 1 else 1)
    if exif.get(0x9003) or ifd0.get(0x0132):
        item["date"] = exif.get(0x9003) or ifd0.get(0x0132)
    if exif.get(0x9011):
        item["offset"] = exif[0x9011]
    if ifd0.get(0x010F):
        item["make"] = ifd0[0x010F]
    if ifd0.get(0x0110):
        item["model"] = ifd0[0x0110]


def to_epoch(item):
    if item.get("iso"):
        s = item["iso"].replace("Z", "+00:00")
        s = re.sub(r"([+-]\d\d)(\d\d)$", r"\1:\2", s)
        try:
            d = datetime.fromisoformat(s)
            if d.tzinfo:
                return int(d.timestamp()), True
        except ValueError:
            pass
    date = item.get("date")
    if not date:
        return None, False
    m = re.match(r"(\d{4})[:-](\d\d)[:-](\d\d)[ T](\d\d):(\d\d):(\d\d)", date)
    if not m:
        return None, False
    y, mo, d, h, mi, s = map(int, m.groups())
    if y < 1990:
        return None, False
    off = item.get("offset")
    if off and re.match(r"^[+-]\d\d:\d\d$", off):
        sign = -1 if off[0] == "-" else 1
        tz = timezone(sign * timedelta(hours=int(off[1:3]), minutes=int(off[4:6])))
        known = True
    elif "lat" in item and 6 <= item["lat"] <= 37.5 and 68 <= item["lon"] <= 97.5:
        tz, known = timezone(timedelta(hours=5, minutes=30)), True
    elif "lon" in item:
        tz, known = timezone(timedelta(hours=round(item["lon"] / 15))), False
    else:
        tz, known = datetime.now().astimezone().tzinfo, False
    return int(datetime(y, mo, d, h, mi, s, tzinfo=tz).timestamp()), known


def apply_sidecar(item, path):
    try:
        d = load_json(path, {})
    except ValueError:
        return
    if "lat" not in item:
        for key in ("geoDataExif", "geoData"):
            g = d.get(key) or {}
            if g.get("latitude") and g.get("longitude") and not (abs(g["latitude"]) < 1e-9 and abs(g["longitude"]) < 1e-9):
                item["lat"], item["lon"] = g["latitude"], g["longitude"]
                if g.get("altitude"):
                    item["alt"] = g["altitude"]
                item["source"] = "takeout"
                break
    ts = (d.get("photoTakenTime") or {}).get("timestamp")
    if ts and not item.get("date") and not item.get("iso"):
        item["epoch"] = int(ts)


def cmd_scan(a):
    folder = os.path.abspath(os.path.expanduser(a.folder))
    if not os.path.isdir(folder):
        die(f"folder not found: {folder}")
    work = Work(a.work)
    paths, sidecars = media_files(folder)
    if not paths:
        die("no photos or videos found in that folder")
    log(f"Found {len(paths)} photos and videos in {folder}")
    items = reader_exiftool(paths)
    reader = "exiftool"
    if items is None:
        items, reader = reader_swift(paths, work), "macOS ImageIO"
    if items is None:
        reader = "built-in JPEG reader (HEIC and video need macOS or exiftool)"
        items = [jpeg_exif(p) if os.path.splitext(p)[1].lower() in (".jpg", ".jpeg") else {"path": p, "kind": "video" if os.path.splitext(p)[1].lower() in VIDEO_EXT else "image"} for p in paths]
    log(f"  reader: {reader}")
    if reader.startswith("built-in"):
        other = sum(1 for p in paths if os.path.splitext(p)[1].lower() not in (".jpg", ".jpeg"))
        if other:
            log(f"  WARNING: {other} HEIC/PNG/video files cannot be read by the built-in reader and will show as 'no location'.")
            log("  Fix: on a Mac run `xcode-select --install`; anywhere else install exiftool (https://exiftool.org). Then scan again.")
    counts = Counter()
    out, devices = [], Counter()
    for it in items:
        path = it.get("path") or ""
        name = os.path.basename(path)
        ext = os.path.splitext(name)[1].lower()
        side = find_sidecar(path, sidecars) if sidecars else None
        if side:
            apply_sidecar(it, side)
        counts["total"] += 1
        if it.get("kind") == "video":
            counts["videos"] += 1
        shot = "screenshot" in name.lower() or "screenshot" in (it.get("comment") or "").lower() or (ext == ".png" and not it.get("make"))
        if shot:
            counts["screenshots"] += 1
            continue
        if it.get("error"):
            counts["unreadable"] += 1
            continue
        if "epoch" in it:
            t, known = it["epoch"], True
        else:
            t, known = to_epoch(it)
        if "lat" not in it or "lon" not in it or (abs(it["lat"]) < 1e-9 and abs(it["lon"]) < 1e-9):
            counts["no_location"] += 1
            if not it.get("make") and not it.get("date"):
                counts["no_metadata"] += 1
            continue
        if t is None:
            counts["no_date"] += 1
            continue
        if it.get("model"):
            devices[it["model"]] += 1
        out.append({"f": os.path.relpath(path, folder), "t": t, "lat": round(float(it["lat"]), 6), "lon": round(float(it["lon"]), 6),
                    "alt": round(float(it["alt"])) if it.get("alt") is not None else None, "v": 1 if it.get("kind") == "video" else 0,
                    "tz": 1 if known else 0, "w": it.get("w") or 0, "h": it.get("h") or 0, "m": it.get("model") or ""})
    out.sort(key=lambda x: (x["t"], len(x["f"])))
    stills = defaultdict(list)
    for x in out:
        if not x["v"]:
            stills[os.path.splitext(x["f"])[0].lower()].append(x["t"])
    kept, seen, last = [], set(), None
    for x in out:
        if x["v"] and any(abs(t - x["t"]) <= 5 for t in stills.get(os.path.splitext(x["f"])[0].lower(), ())):
            counts["live_videos"] += 1
            continue
        key = (x["t"], round(x["lat"], 5), round(x["lon"], 5))
        if key in seen:
            counts["duplicates"] += 1
            continue
        seen.add(key)
        if last and not x["v"] and not last["v"] and x["t"] - last["t"] <= 1 and x["m"] == last["m"] and hav((x["lat"], x["lon"]), (last["lat"], last["lon"])) < 0.03:
            counts["burst"] += 1
            continue
        kept.append(x)
        last = x
    out = kept
    counts["located"] = len(out)
    save_json(work.p("photos.json"), {"folder": folder, "reader": reader, "counts": counts, "devices": devices.most_common(5), "items": out})
    log("")
    log(f"Read {counts['total']} files on this computer (nothing was uploaded):")
    log(f"  {counts['located']} have a location and a date")
    merged = counts["live_videos"] + counts["duplicates"] + counts["burst"]
    if merged:
        parts = [f"{n} {w}{'' if n == 1 else 's'}" for n, w in ((counts['live_videos'], "Live Photo video"), (counts['duplicates'], "duplicate or edited copy"), (counts['burst'], "burst shot")) if n]
        log(f"  {merged} merged so each moment counts once ({', '.join(parts).replace('copys', 'copies')})")
    log(f"  {counts['no_location']} have no location ({counts['no_metadata']} have no camera data at all, usually WhatsApp or downloaded images)")
    if counts["screenshots"]:
        log(f"  {counts['screenshots']} screenshots skipped")
    if counts["no_date"] or counts["unreadable"]:
        log(f"  {counts['no_date']} without a date, {counts['unreadable']} unreadable")
    if out:
        d0 = datetime.fromtimestamp(out[0]["t"]).date()
        d1 = datetime.fromtimestamp(out[-1]["t"]).date()
        log(f"  dates: {d0} to {d1}")
    if devices:
        log("  cameras: " + ", ".join(f"{m} ({n})" for m, n in devices.most_common(3)))
    log(f'Next: python3 "{os.path.abspath(__file__)}" analyze --work "{work.dir}"')


class Places:
    def __init__(self):
        self.rows = []
        with gzip.open(os.path.join(ASSETS, "places.tsv.gz"), "rt", encoding="utf-8") as f:
            for line in f:
                n, la, lo, kind, pop, cc = line.rstrip("\n").split("\t")
                self.rows.append((float(la), float(lo), n, kind, int(pop or 0), cc))
        self.grid = defaultdict(list)
        for r in self.rows:
            self.grid[(int(r[0] // 1), int(r[1] // 1))].append(r)

    def near(self, lat, lon, km):
        out = []
        for gx in range(int(lat // 1) - 1, int(lat // 1) + 2):
            for gy in range(int(lon // 1) - 1, int(lon // 1) + 2):
                for r in self.grid.get((gx, gy), ()):
                    d = hav((lat, lon), (r[0], r[1]))
                    if d <= km:
                        out.append((d, r))
        return sorted(out)

    ALIAS = {"Cape Comorin": "Kanyakumari", "Kanniyakumari": "Kanyakumari", "Pololem": "Palolem", "Nandidroog": "Nandi Hills",
             "Fortaleza Dos Reis Magos": "Reis Magos Fort", "Pandit Deen Dayal Upadhyaya Nagar": "DDU Nagar", "Bombay": "Mumbai",
             "Calcutta": "Kolkata", "Madras": "Chennai", "Bangalore": "Bengaluru", "Gurgaon": "Gurugram", "Trivandrum": "Thiruvananthapuram"}

    @classmethod
    def tidy(cls, n):
        pre = "near " if n.startswith("near ") else ""
        n = re.sub(r"\s+Jn$", "", n[len(pre):])
        n = " ".join(w[:1].upper() + w[1:] if len(w) > 2 and w[:1].islower() else w for w in n.split(" "))
        return pre + cls.ALIAS.get(n, n)

    def name(self, lat, lon):
        n, cc = self.raw_name(lat, lon)
        return self.tidy(n), cc

    def raw_name(self, lat, lon):
        cands = self.near(lat, lon, 40)
        for d, r in cands:
            if (r[3] == "pass" and d <= 6) or (r[3] == "glacier" and d <= 5):
                return r[2], r[5]
        cities = [(d, r) for d, r in cands if r[3] == "city" and r[4] >= 100000 and d <= 10]
        if cities:
            d, r = min(cities, key=lambda x: x[0] / (1 + math.log10(x[1][4]) / 3))
            return r[2], r[5]
        for d, r in cands:
            if r[3] in ("lake", "waterfall", "beach", "camp", "fort", "cape") and d <= 2.5:
                return r[2], r[5]
        towns = [(d, r) for d, r in cands if r[3] in ("city", "town", "village", "station")]
        if towns:
            best = min(towns, key=lambda x: (x[0] + (1.5 if x[1][4] == 0 else 0)) / (1 + math.log10(1 + x[1][4]) / 3) + (0.5 if x[1][3] == "station" else 0))
            if best[0] <= 12:
                return best[1][2], best[1][5]
            return "near " + towns[0][1][2], towns[0][1][5]
        areas = [(d, r) for d, r in cands if r[3] in ("area", "hill", "valley", "peak") and d <= 30]
        if areas:
            return areas[0][1][2], areas[0][1][5]
        far = []
        for gx in range(int(lat // 1) - 4, int(lat // 1) + 5):
            for gy in range(int(lon // 1) - 4, int(lon // 1) + 5):
                for r in self.grid.get((gx, gy), ()):
                    if r[3] in ("city", "town"):
                        far.append((hav((lat, lon), (r[0], r[1])), r))
        if far:
            d, r = min(far)
            return "near " + r[2], r[5]
        return f"{lat:.2f}, {lon:.2f}", ""


class States:
    def __init__(self):
        g = load_json(os.path.join(ASSETS, "india-states.geojson"))
        self.names = [f["properties"]["name"] for f in g["features"]]
        self.polys = []
        for si, f in enumerate(g["features"]):
            geom = f["geometry"]
            for poly in ([geom["coordinates"]] if geom["type"] == "Polygon" else geom["coordinates"]):
                xs, ys = [p[0] for p in poly[0]], [p[1] for p in poly[0]]
                self.polys.append((si, (min(xs), min(ys), max(xs), max(ys)), poly))
        self.geo = g

    @staticmethod
    def inside(ring, x, y):
        c, j = False, len(ring) - 1
        for i in range(len(ring)):
            xi, yi = ring[i]
            xj, yj = ring[j]
            if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
                c = not c
            j = i
        return c

    def of(self, lon, lat):
        for si, (x0, y0, x1, y1), poly in self.polys:
            if x0 <= lon <= x1 and y0 <= lat <= y1 and self.inside(poly[0], lon, lat) and not any(self.inside(h, lon, lat) for h in poly[1:]):
                return si
        return -1


def sun_times(lat, lon, ts, tzh):
    d = datetime.fromtimestamp(ts, timezone(timedelta(hours=tzh)))
    g = 2 * math.pi / 365 * (d.timetuple().tm_yday - 1)
    eq = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g) - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    decl = 0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g) + 0.000907 * math.sin(2 * g)
    cos_ha = math.cos(math.radians(90.833)) / (math.cos(math.radians(lat)) * math.cos(decl)) - math.tan(math.radians(lat)) * math.tan(decl)
    ha = math.degrees(math.acos(max(-1, min(1, cos_ha))))
    noon = 720 - 4 * lon - eq + tzh * 60
    return (noon - 4 * ha) / 60, (noon + 4 * ha) / 60


def simplify(pts, tol_km):
    if len(pts) < 3:
        return pts
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        ax, ay = pts[a]
        bx, by = pts[b]
        k = math.cos(math.radians((ay + by) / 2)) * 111
        best, bi = 0, -1
        for i in range(a + 1, b):
            px, py = (pts[i][0] - ax) * k, (pts[i][1] - ay) * 111
            dx, dy = (bx - ax) * k, (by - ay) * 111
            L = dx * dx + dy * dy
            t = max(0, min(1, (px * dx + py * dy) / L)) if L else 0
            d = math.hypot(px - t * dx, py - t * dy)
            if d > best:
                best, bi = d, i
        if best > tol_km:
            keep[bi] = True
            stack += [(a, bi), (bi, b)]
    return [p for p, k in zip(pts, keep) if k]


def cmd_analyze(a):
    work = Work(a.work)
    scan = load_json(work.p("photos.json"))
    if not scan:
        die("run scan first")
    items = scan["items"]
    tzh = 5.5
    local = lambda ts: datetime.fromtimestamp(ts, timezone(timedelta(hours=tzh)))
    if a.year:
        items = [p for p in items if local(p["t"]).year == a.year]
    if a.since:
        t0 = datetime.fromisoformat(a.since).replace(tzinfo=timezone(timedelta(hours=tzh))).timestamp()
        items = [p for p in items if p["t"] >= t0]
    if len(items) < 10:
        die(f"only {len(items)} photos with a location in that range; the atlas needs at least 10")
    places, states = Places(), States()
    for p in items:
        p["air"] = p["alt"] is not None and p["alt"] > AIR_ALT
    ground = [p for p in items if not p["air"]]
    if a.home:
        hl = [float(x) for x in a.home.split(",")]
        home = (hl[0], hl[1])
    else:
        days = defaultdict(set)
        for p in ground:
            days[(round(p["lat"] * 10), round(p["lon"] * 10))].add(local(p["t"]).date())
        cell = max(days, key=lambda c: len(days[c]))
        inc = [p for p in ground if (round(p["lat"] * 10), round(p["lon"] * 10)) == cell]
        home = (sorted(x["lat"] for x in inc)[len(inc) // 2], sorted(x["lon"] for x in inc)[len(inc) // 2])
    big = [(dd, r) for dd, r in places.near(home[0], home[1], 25) if r[3] == "city" and r[4] >= 100000]
    home_name = places.tidy(min(big, key=lambda x: x[0] / (1 + math.log10(x[1][4]) / 3))[1][2]) if big else places.name(*home)[0]
    for p in items:
        p["home"] = hav((p["lat"], p["lon"]), home) <= HOME_R
        p["state"] = states.of(p["lon"], p["lat"]) if not p["air"] else -1

    trips, cur = [], None
    for p in ground:
        if not p["home"]:
            if cur and p["t"] - cur["last"] > 48 * 3600:
                trips.append(cur)
                cur = None
            if not cur:
                cur = {"photos": [], "last": p["t"]}
            cur["photos"].append(p)
            cur["last"] = p["t"]
        elif cur and p["t"] - cur["last"] > 6 * 3600:
            trips.append(cur)
            cur = None
    if cur:
        trips.append(cur)
    trips = [t for t in trips if len(t["photos"]) >= 5 and t["photos"][-1]["t"] - t["photos"][0]["t"] >= 2 * 3600]
    for i, t in enumerate(trips):
        t["t0"], t["t1"] = t["photos"][0]["t"], t["photos"][-1]["t"]
        for p in t["photos"]:
            p["trip"] = i
    for p in items:
        p.setdefault("trip", -1)
        if p["air"]:
            for i, t in enumerate(trips):
                if t["t0"] - 8 * 3600 <= p["t"] <= t["t1"] + 8 * 3600:
                    p["trip"] = i

    flights, ground_km, flight_km, day_km = [], 0.0, 0.0, defaultdict(float)
    for x, y in zip(ground, ground[1:]):
        if x["home"] and y["home"]:
            continue
        d = hav((x["lat"], x["lon"]), (y["lat"], y["lon"]))
        hours = max(0.01, (y["t"] - x["t"]) / 3600)
        if d > 150 and (d / hours > 220 or d > 700):
            flight_km += d
            flights.append([[x["lon"], x["lat"]], [y["lon"], y["lat"]], x["t"], y["t"], round(d)])
        else:
            k = d * (1.15 if d > 15 else 1.0)
            ground_km += k
            if d < 60:
                day_km[local(y["t"]).date()] += k

    clusters = defaultdict(list)
    for p in ground:
        if not p["home"]:
            clusters[(round(p["lat"] / 0.03), round(p["lon"] / 0.03))].append(p)
    named = defaultdict(list)
    for c, ps in clusters.items():
        la = sum(p["lat"] for p in ps) / len(ps)
        lo = sum(p["lon"] for p in ps) / len(ps)
        nm, cc = places.name(la, lo)
        for p in ps:
            p["place"], p["cc"] = nm, cc
        named[nm] += ps
    for p in items:
        if p["home"]:
            p["place"] = home_name
        elif "place" not in p:
            p["place"], p["cc"] = places.name(p["lat"], p["lon"]) if not p["air"] else ("In the air", "")

    visited, state_count = {}, Counter()
    for p in items:
        if p["state"] >= 0:
            state_count[p["state"]] += 1
            visited.setdefault(p["state"], {"t": p["t"], "place": p["place"], "trip": p["trip"]})
    countries = sorted({p.get("cc") for p in ground if p.get("cc")} | ({"IN"} if visited else set()))

    heroes, hero_of = [], {}

    def add_hero(p, label=None):
        key = p["f"]
        if key in hero_of:
            return hero_of[key]
        heroes.append({"src": p["f"], "place": label or p["place"], "lat": p["lat"], "lon": p["lon"], "t": p["t"], "trip": p["trip"], "alt": p["alt"] or 0})
        hero_of[key] = len(heroes) - 1
        return hero_of[key]

    def best_photo(ps):
        stills = [p for p in ps if not p["v"]] or ps
        la = sum(p["lat"] for p in stills) / len(stills)
        lo = sum(p["lon"] for p in stills) / len(stills)
        return min(stills, key=lambda p: (-round((p["w"] * p["h"]) / 2e6), hav((p["lat"], p["lon"]), (la, lo))))

    trip_out = []
    for i, t in enumerate(trips):
        tp = [p for p in items if p["trip"] == i]
        tg = [p for p in tp if not p["air"]]
        by_place = Counter(p["place"] for p in tg)
        hero_ids = []
        for nm, n in by_place.most_common(10):
            if len(hero_ids) >= 8 or (hero_ids and n < max(4, 0.03 * len(tg))):
                break
            hero_ids.append(add_hero(best_photo([p for p in tg if p["place"] == nm])))
        hi = max(tg, key=lambda p: p["alt"] or 0)
        anchor = {"lat": home[0], "lon": home[1]}
        chain = [anchor] + tg + [anchor]
        tkm, has_flight = 0.0, False
        for x, y in zip(chain, chain[1:]):
            d = hav((x["lat"], x["lon"]), (y["lat"], y["lon"]))
            if "t" in x and "t" in y and d > 150 and (d / max(0.01, (y["t"] - x["t"]) / 3600) > 220 or d > 700):
                has_flight = True
                continue
            if ("t" not in x or "t" not in y) and d > 700:
                continue
            tkm += d * (1.15 if d > 15 else 1.0)
        tflights = [f for f in flights if t["t0"] - 36 * 3600 <= f[3] and f[2] <= t["t1"] + 36 * 3600]
        has_flight = has_flight or bool(tflights) or any(p["air"] for p in tp)
        fkm = sum(f[4] for f in tflights)
        lines, seg = [], []
        if tg and hav(home, (tg[0]["lat"], tg[0]["lon"])) < 900 and not has_flight:
            seg.append([home[1], home[0]])
        prev = None
        for p in tg:
            if prev and (hav((prev["lat"], prev["lon"]), (p["lat"], p["lon"])) > 150 and (p["t"] - prev["t"]) < 4 * 3600 or hav((prev["lat"], prev["lon"]), (p["lat"], p["lon"])) > 400):
                if len(seg) > 1:
                    lines.append(seg)
                seg = []
            if not seg or hav((seg[-1][1], seg[-1][0]), (p["lat"], p["lon"])) >= 1.0:
                seg.append([p["lon"], p["lat"]])
            prev = p
        if tg and hav(home, (tg[-1]["lat"], tg[-1]["lon"])) < 900 and not has_flight:
            seg.append([home[1], home[0]])
        if len(seg) > 1:
            lines.append(seg)
        lines = [[[round(x, 4), round(y, 4)] for x, y in simplify(l, 0.05)] for l in lines]
        prof, acc = [], 0.0
        for x, y in zip(tg, tg[1:]):
            d = hav((x["lat"], x["lon"]), (y["lat"], y["lon"]))
            if d > 150:
                continue
            acc += d
            if y["alt"] is not None:
                prof.append([round(acc, 1), round(y["alt"])])
        st = sorted({p["state"] for p in tg if p["state"] >= 0}, key=lambda s: visited[s]["t"])
        byd = defaultdict(list)
        for p in tp:
            byd[local(p["t"]).date()].append(p)
        daylog, prev_place, prev_pt, t_d0 = [], home_name, None, local(t["t0"]).date()
        for dd in sorted(byd):
            ps = byd[dd]
            gp = [p for p in ps if not p["air"]]
            km = 0.0
            if prev_pt is None and gp and not has_flight:
                d = hav(home, (gp[0]["lat"], gp[0]["lon"]))
                km += d * 1.15 if d < 700 else 0
            seq = ([prev_pt] if prev_pt else []) + gp
            for x, y in zip(seq, seq[1:]):
                d = hav((x["lat"], x["lon"]), (y["lat"], y["lon"]))
                if d > 150 and (d / max(0.01, (y["t"] - x["t"]) / 3600) > 220 or d > 700):
                    continue
                km += d * (1.15 if d > 15 else 1.0)
            fly = sum(f[4] for f in tflights if local(f[3]).date() == dd)
            if gp:
                frm, to = prev_place, gp[-1]["place"]
                top = Counter(p["place"] for p in gp).most_common(1)[0][0]
                prev_place, prev_pt = to, gp[-1]
            else:
                frm = to = top = "In the air"
            pts = gp or ps
            daylog.append({"d": dd.isoformat(), "n": (dd - t_d0).days + 1, "photos": len(ps), "km": round(km), "fly": round(fly),
                           "from": frm, "to": to, "top": top, "alt": round(max((p["alt"] or 0) for p in gp)) if gp else 0,
                           "hero": next((h for h in hero_ids if local(heroes[h]["t"]).date() == dd), -1),
                           "bbox": [min(p["lon"] for p in pts), min(p["lat"] for p in pts), max(p["lon"] for p in pts), max(p["lat"] for p in pts)]})
        top = [nm for nm, n in by_place.most_common(6)]
        region = Counter(states.names[p["state"]] for p in tg if p["state"] >= 0).most_common(4)
        d0, d1 = local(t["t0"]).date(), local(t["t1"]).date()
        cover = hero_ids[0] if hero_ids else -1
        trip_out.append({"id": f"t{i + 1}", "name": top[0] if top else f"Trip {i + 1}", "sub": " · ".join(top[1:4]), "mode": "flight" if has_flight else "road",
                         "start": d0.isoformat(), "end": d1.isoformat(), "days": (d1 - d0).days + 1, "nights": (d1 - d0).days,
                         "photos": len(tp), "km": round(tkm + fkm), "ground_km": round(tkm), "flight_km": round(fkm),
                         "highest": {"alt": round(hi["alt"] or 0), "place": hi["place"], "lon": hi["lon"], "lat": hi["lat"]},
                         "states": st, "cover": cover, "heroes": hero_ids, "lines": lines, "profile": prof[:: max(1, len(prof) // 260)],
                         "center": [round(sum(p["lon"] for p in tg) / len(tg), 4), round(sum(p["lat"] for p in tg) / len(tg), 4)],
                         "top_places": top, "region": ", ".join(r[0] for r in region), "flights": [f[:4] for f in tflights], "daylog": daylog})

    hi = max(ground, key=lambda p: p["alt"] or -1e9)
    air = [p for p in items if p["air"]]
    far = max(ground, key=lambda p: hav((p["lat"], p["lon"]), home))
    by_day = Counter(local(p["t"]).date() for p in items)
    busy_day, busy_n = by_day.most_common(1)[0]
    busy_place = Counter(p["place"] for p in items if local(p["t"]).date() == busy_day).most_common(1)[0][0]
    records = {
        "highest": {"alt": round(hi["alt"] or 0), "place": hi["place"], "lon": hi["lon"], "lat": hi["lat"], "t": hi["t"], "trip": hi["trip"], "hero": add_hero(hi)},
        "highest_air": None,
        "farthest": {"km": round(hav((far["lat"], far["lon"]), home)), "place": far["place"], "lon": far["lon"], "lat": far["lat"], "t": far["t"], "trip": far["trip"], "hero": add_hero(far)},
        "busiest": {"day": busy_day.isoformat(), "n": busy_n, "place": busy_place},
        "longest_day": None,
        "top_place": None,
    }
    if air:
        h = max(air, key=lambda p: p["alt"])
        records["highest_air"] = {"alt": round(h["alt"]), "lon": h["lon"], "lat": h["lat"], "t": h["t"], "hero": add_hero(h, "In the air")}
    if day_km:
        dmax = max(day_km.items(), key=lambda kv: kv[1])
        dp = [p for p in ground if local(p["t"]).date() == dmax[0]]
        records["longest_day"] = {"day": dmax[0].isoformat(), "km": round(dmax[1]), "from": dp[0]["place"], "to": dp[-1]["place"]}
    out_places = Counter(p["place"] for p in ground if not p["home"])
    if out_places:
        nm, n = out_places.most_common(1)[0]
        records["top_place"] = {"place": nm, "n": n, "hero": add_hero(best_photo([p for p in ground if p["place"] == nm]))}

    golden = night = 0
    for p in ground:
        lt = local(p["t"])
        h = lt.hour + lt.minute / 60
        rise, set_ = sun_times(p["lat"], p["lon"], p["t"], tzh)
        golden += abs(h - set_) <= 0.75 or abs(h - rise) <= 0.75
        night += h >= 22 or h < 4
    first, last = local(items[0]["t"]).date(), local(items[-1]["t"]).date()
    timeline = [by_day.get(first + timedelta(days=i), 0) for i in range((last - first).days + 1)]
    rnd = random.Random(7)
    stills = [p for p in items if not p["v"]]
    mosaic = [p["f"] for p in rnd.sample(stills, min(96, len(stills)))]
    years = sorted({local(p["t"]).year for p in items})
    label = str(years[0]) if len(years) == 1 else f"{years[0]}–{years[-1]}"
    lib = scan["counts"]
    atlas = {
        "meta": {"label": label, "home": {"name": home_name, "lat": home[0], "lon": home[1]}, "home_r": HOME_R, "start": first.isoformat(), "end": last.isoformat(),
                 "library": {"total": lib.get("total", 0), "located": len(items), "screenshots": lib.get("screenshots", 0), "no_location": lib.get("no_location", 0)},
                 "folder": scan["folder"], "countries": countries},
        "photos": [[p["t"], p["lon"], p["lat"], round(p["alt"] or 0), p["trip"], hero_of.get(p["f"], -1), p["state"], 2 if p["air"] else 0] for p in items],
        "heroes": heroes, "mosaic": mosaic, "trips": trip_out, "flights": flights,
        "states": {"names": states.names, "visited": [{"id": s, **visited[s], "photos": state_count[s]} for s in sorted(visited, key=lambda s: visited[s]["t"])]},
        "stats": {"km": round(ground_km + flight_km), "ground_km": round(ground_km), "flight_km": round(flight_km), "trips": len(trip_out),
                  "nights_away": sum(t["nights"] for t in trip_out), "states": len(visited), "states_total": len(states.names), "countries": len(countries),
                  "golden_pct": round(100 * golden / max(1, len(ground))), "night_pct": round(100 * night / max(1, len(ground)))},
        "records": records,
        "timeline": {"start": first.isoformat(), "counts": timeline},
    }
    save_json(work.p("atlas.json"), atlas)
    names_path = work.p("names.json")
    old = load_json(names_path, None)
    kept = 0
    entries = {}
    old_trips = (old or {}).get("trips") or {}
    by_dates = {(v.get("start"), v.get("end")): v for v in old_trips.values() if v.get("start")}
    for t in trip_out:
        undated = old_trips.get(t["id"]) if not (old_trips.get(t["id"]) or {}).get("start") else None
        prev = by_dates.get((t["start"], t["end"])) or undated
        kept += bool(prev)
        entries[t["id"]] = {**prev, "start": t["start"], "end": t["end"]} if prev else {"name": t["name"], "sub": t["sub"], "mode": t["mode"], "start": t["start"], "end": t["end"]}
    save_json(names_path, {"title": (old or {}).get("title") or f"My {label}", "home": (old or {}).get("home") or home_name,
                           "places": (old or {}).get("places") or {}, "trips": entries})
    s = atlas["stats"]
    print(f"HOME: {home_name} ({home[0]:.3f}, {home[1]:.3f}) · {len(items)} located photos · {first} to {last}")
    print(f"TOTAL: ~{s['km']:,} km ({s['ground_km']:,} on the ground, {s['flight_km']:,} flying, {len(flights)} flights) · {s['states']}/{s['states_total']} Indian states & UTs · {s['countries']} {'country' if s['countries'] == 1 else 'countries'}")
    print("STATES (in the order first visited): " + ", ".join(f"{states.names[v['id']]} ({v['photos']})" for v in atlas["states"]["visited"]))
    print(f"RECORDS: highest {records['highest']['alt']} m at {records['highest']['place']} · farthest {records['farthest']['km']} km at {records['farthest']['place']} · busiest day {busy_day} ({busy_n} photos at {busy_place})")
    print("TRIPS (write better names in names.json):")
    for t in trip_out:
        print(f"  {t['id']}: {t['start']} to {t['end']} · {t['photos']} photos · ~{t['km']:,} km · {t['mode']} · highest {t['highest']['alt']} m · states: {t['region'] or '-'}")
        print(f"      places: {', '.join(t['top_places'])}")
    labels = defaultdict(list)
    for p in items:
        if not p["home"] and not p["air"]:
            labels[p["place"]].append(p)
    shown = {h["place"] for h in heroes} | {x for t in trip_out for x in t["top_places"]} | {v["place"] for v in atlas["states"]["visited"]}
    shown |= {d[k] for t in trip_out for d in t["daylog"] for k in ("from", "to", "top")}
    shown |= {r[k] for r in records.values() if r for k in ("place", "from", "to") if k in r}
    print("PLACE LABELS shown on the page (label · photos · a position · highest m). Fix wrong or odd ones in names.json \"places\" using the exact label as the key:")
    for nm in sorted(shown - {home_name, "In the air"}, key=lambda n: -len(labels.get(n, []))):
        ps = labels.get(nm) or [p for p in items if p["place"] == nm]
        if ps:
            print(f"  {nm} · {len(ps)} · {ps[len(ps) // 2]['lat']:.3f},{ps[len(ps) // 2]['lon']:.3f} · {round(max((p['alt'] or 0) for p in ps))}")
    if old:
        print(f"Kept your names for {kept} of {len(trip_out)} trips (matched by dates).")
    print(f"Names file: {names_path}")


def thumb(src, dst, px):
    if os.path.exists(dst):
        return True
    if sys.platform == "darwin" and shutil.which("sips"):
        r = subprocess.run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", "78", "-Z", str(px), src, "--out", dst], capture_output=True)
        if r.returncode == 0 and os.path.exists(dst):
            return True
    if shutil.which("ffmpeg"):
        r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", src, "-frames:v", "1", "-vf", f"scale='min({px},iw)':-2", "-q:v", "4", dst], capture_output=True)
        return r.returncode == 0 and os.path.exists(dst)
    return False


def cmd_build(a):
    work = Work(a.work)
    atlas = load_json(work.p("atlas.json"))
    if not atlas:
        die("run analyze first")
    names = load_json(work.p("names.json"), {})
    dated = {(v.get("start"), v.get("end")): v for v in (names.get("trips") or {}).values() if v.get("start")}
    for t in atlas["trips"]:
        n = dated.get((t["start"], t["end"])) or (names.get("trips") or {}).get(t["id"]) or {}
        t["name"], t["sub"], t["mode"] = n.get("name") or t["name"], n.get("sub", t["sub"]), n.get("mode") or t["mode"]
    if names.get("home"):
        old = atlas["meta"]["home"]["name"]
        atlas["meta"]["home"]["name"] = names["home"]
        for t in atlas["trips"]:
            for d in t.get("daylog", []):
                for k in ("from", "to", "top"):
                    d[k] = names["home"] if d[k] == old else d[k]
    fix = names.get("places") or {}
    if fix:
        for h in atlas["heroes"]:
            h["place"] = fix.get(h["place"], h["place"])
        for t in atlas["trips"]:
            t["highest"]["place"] = fix.get(t["highest"]["place"], t["highest"]["place"])
            t["top_places"] = list(dict.fromkeys(fix.get(x, x) for x in t["top_places"]))
            for d in t.get("daylog", []):
                for k in ("from", "to", "top"):
                    d[k] = fix.get(d[k], d[k])
        for r in atlas["records"].values():
            if r:
                for k in ("place", "from", "to"):
                    if k in r:
                        r[k] = fix.get(r[k], r[k])
        for v in atlas["states"]["visited"]:
            v["place"] = fix.get(v["place"], v["place"])
    atlas["meta"]["title"] = names.get("title") or f"My {atlas['meta']['label']}"
    atlas["meta"]["private"] = bool(a.private)
    atlas["meta"]["sample"] = bool(a.sample)
    out = os.path.abspath(os.path.expanduser(a.out or work.p("atlas")))
    os.makedirs(os.path.join(out, "thumbs"), exist_ok=True)
    folder = atlas["meta"].pop("folder")
    made = 0
    for i, h in enumerate(atlas["heroes"]):
        src = os.path.join(folder, h.pop("src"))
        key = hashlib.md5(src.encode()).hexdigest()[:12]
        dst = os.path.join(out, "thumbs", f"h-{key}.jpg")
        video = os.path.splitext(src)[1].lower() in VIDEO_EXT
        ok = (not video or shutil.which("ffmpeg")) and thumb(src, dst, 1100)
        h["file"] = f"thumbs/h-{key}.jpg" if ok else ""
        made += bool(ok)
    mos = []
    for f in atlas.pop("mosaic"):
        key = hashlib.md5(os.path.join(folder, f).encode()).hexdigest()[:12]
        if thumb(os.path.join(folder, f), os.path.join(out, "thumbs", f"m-{key}.jpg"), 160):
            mos.append(f"thumbs/m-{key}.jpg")
    atlas["mosaic"] = mos
    for h in atlas["heroes"]:
        h.setdefault("ratio", 1.5)
    geo = {"states": load_json(os.path.join(ASSETS, "india-states.geojson")), "india": load_json(os.path.join(ASSETS, "india-outline.geojson"))}
    tpl = open(os.path.join(ASSETS, "template.html"), encoding="utf-8").read()
    blob = "window.ATLAS=" + json.dumps(atlas, ensure_ascii=False, separators=(",", ":")) + ";window.ATLAS_GEO=" + json.dumps(geo, separators=(",", ":")) + ";"
    html = tpl.replace("/*__ATLAS__*/", blob.replace("</", "<\\/"))
    page = os.path.join(out, "index.html")
    with open(page, "w", encoding="utf-8") as f:
        f.write(html)
    log(f"Made {made} photo previews and {len(mos)} mosaic tiles (on this computer).")
    print(f"PAGE: {page}")
    print(f"PHOTO PREVIEWS: {os.path.join(out, 'thumbs')} (real previews of the person's photos; keep the folder next to index.html)")
    print("Open it in a browser. It needs internet for the map background only. Add ?private to blur every photo.")


def chrome():
    cands = [os.environ.get("CHROME_PATH")] if os.environ.get("CHROME_PATH") else []
    cands += ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/Applications/Chromium.app/Contents/MacOS/Chromium",
              "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge", "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"]
    cands += [shutil.which(n) for n in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge", "chrome")]
    return next((c for c in cands if c and os.path.exists(c)), None)


class Browser:
    def __init__(self, width=1600, height=900):
        self.exe, self.proc, self.sock = chrome(), None, None
        if not self.exe:
            return
        self.tmp = tempfile.mkdtemp(prefix="atlas-")
        self.proc = subprocess.Popen([self.exe, "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={self.tmp}", "--no-first-run", "--hide-scrollbars",
                                      "--ignore-gpu-blocklist", "--enable-unsafe-swiftshader", "--allow-file-access-from-files", f"--window-size={width},{height}", "about:blank"],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            port_file, t0 = os.path.join(self.tmp, "DevToolsActivePort"), time.time()
            while not os.path.exists(port_file) or not open(port_file).read().strip():
                if time.time() - t0 > 20:
                    raise TimeoutError("browser did not start")
                time.sleep(.2)
            port = int(open(port_file).read().split()[0])
            pages = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=10).read())
            page = next(t for t in pages if t["type"] == "page")
            u = urllib.parse.urlparse(page["webSocketDebuggerUrl"])
            self.sock = socket.create_connection((u.hostname, u.port), timeout=90)
            key = base64.b64encode(os.urandom(16)).decode()
            self.sock.sendall(f"GET {u.path} HTTP/1.1\r\nHost: {u.hostname}:{u.port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n".encode())
            self.buf = b""
            while b"\r\n\r\n" not in self.buf:
                self.buf += self.sock.recv(4096)
            self.buf, self.n = self.buf.split(b"\r\n\r\n", 1)[1], 0
            self.call("Page.enable")
            self.call("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1, mobile=False)
        except Exception as e:
            log(f"  browser automation unavailable ({str(e)[:60]})")
            self.close()

    def ok(self):
        return self.sock is not None

    def take(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(1 << 16)
            if not chunk:
                raise ConnectionError("browser closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def call(self, method, **params):
        self.n += 1
        data, mask = json.dumps({"id": self.n, "method": method, "params": params}).encode(), os.urandom(4)
        head = bytes([0x81, 0x80 | len(data)]) if len(data) < 126 else bytes([0x81, 0xFE]) + struct.pack(">H", len(data)) if len(data) < 65536 else bytes([0x81, 0xFF]) + struct.pack(">Q", len(data))
        self.sock.sendall(head + mask + bytes(c ^ mask[i % 4] for i, c in enumerate(data)))
        msg = b""
        while True:
            b1, b2 = self.take(2)
            ln = b2 & 127
            if ln == 126:
                ln = struct.unpack(">H", self.take(2))[0]
            elif ln == 127:
                ln = struct.unpack(">Q", self.take(8))[0]
            payload = self.take(ln)
            if b1 & 15 == 8:
                raise ConnectionError("browser closed")
            if b1 & 15 in (0, 1, 2):
                msg += payload
                if b1 & 0x80:
                    m, msg = json.loads(msg), b""
                    if m.get("id") == self.n:
                        return m.get("result", {})

    def js(self, expr):
        return self.call("Runtime.evaluate", expression=expr, returnByValue=True).get("result", {}).get("value")

    def shot(self, url, out, ready, settle=2.0, limit=60):
        self.call("Page.navigate", url=url)
        t0 = time.time()
        time.sleep(.8)
        while not self.js(ready):
            if time.time() - t0 > limit:
                return False
            time.sleep(.4)
        time.sleep(settle)
        open(out, "wb").write(base64.b64decode(self.call("Page.captureScreenshot", format="png")["data"]))
        return True

    def close(self):
        try:
            if self.sock:
                self.sock.close()
            if self.proc:
                self.proc.terminate()
                self.proc.wait(timeout=5)
        except Exception:
            pass
        self.sock = None
        shutil.rmtree(getattr(self, "tmp", ""), ignore_errors=True)


def cmd_check(a):
    work = Work(a.work)
    out = os.path.abspath(os.path.expanduser(a.out or work.p("atlas")))
    page = os.path.join(out, "index.html")
    if not os.path.exists(page):
        die("build the page first")
    atlas = load_json(work.p("atlas.json"))
    br = Browser()
    if not br.ok():
        log("No Chrome-family browser found, so no screenshots. Open the page yourself to check it.")
        return
    url = "file://" + urllib.parse.quote(page)
    first = max(atlas["trips"], key=lambda t: t["highest"]["alt"])["id"] if atlas["trips"] else ""
    shots = [("check-overview.png", "?skip", "window.__ready === true && window.__map.areTilesLoaded()", 3)]
    if first:
        shots.append(("check-trip.png", f"?skip&trip={first}", "window.__ready === true && window.__landed === true && window.__map.areTilesLoaded()", 4))
    shots.append(("check-share.png", "?skip&share", "window.__ready === true && document.querySelector('#share.on') !== null", 1.5))
    done = [work.p(n) for n, q, ready, settle in shots if br.shot(url + q, work.p(n), ready, settle)]
    errors = br.js("window.__errors ? window.__errors.join(' | ') : ''")
    br.close()
    log(f"Browser: {br.exe}")
    log("PAGE ERRORS: " + (errors or "none"))
    if len(done) < len(shots):
        log("Some views did not finish loading within 60 s (slow map tiles?). Run check again.")
    log("Screenshots to LOOK AT:")
    for d in done:
        log("  " + d)


def main():
    ap = argparse.ArgumentParser(description="Photo Atlas: map where your photos were taken, on this computer")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan")
    s.add_argument("folder")
    s.add_argument("--work", default="photo-atlas-work")
    s = sub.add_parser("analyze")
    s.add_argument("--work", default="photo-atlas-work")
    s.add_argument("--year", type=int)
    s.add_argument("--since")
    s.add_argument("--home", help="lat,lon of home if the guess is wrong")
    s = sub.add_parser("build")
    s.add_argument("--work", default="photo-atlas-work")
    s.add_argument("--out")
    s.add_argument("--private", action="store_true")
    s.add_argument("--sample", action="store_true")
    s = sub.add_parser("check")
    s.add_argument("--work", default="photo-atlas-work")
    s.add_argument("--out")
    a = ap.parse_args()
    {"scan": cmd_scan, "analyze": cmd_analyze, "build": cmd_build, "check": cmd_check}[a.cmd](a)


if __name__ == "__main__":
    main()
