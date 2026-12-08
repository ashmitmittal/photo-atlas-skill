---
name: photo-atlas
description: Turn a folder of photos (an iPhone/Mac Photos export, Google Takeout, an iCloud download, any camera folder) into an interactive 3D night-globe "Photo Atlas" of everywhere the person went - trips found automatically, km travelled, flights, Indian states visited, records like the highest and farthest photo, a "play my year" flythrough and a 9:16 share card. It reads only each photo's hidden location and date on this computer and never uploads or looks at the photos. Use it whenever someone wants to map their photos, see where they travelled this year, count states or countries visited, make a travel year-in-review, or asks "where have I been", "map my photos", "kitne states ghoom chuka hoon", even if they never say "atlas".
---

# Photo Atlas

Every phone photo carries a hidden label (EXIF) with the date, time, GPS position and altitude. This skill reads only that label, works out the trips and records with plain math, and builds one HTML page with a night globe, 3D satellite trip views and the person's own photos standing on the map.

## Privacy rules (follow them)

- Never open, view or describe the person's photos. You only need the summaries the script prints.
- Everything runs on this computer. Only the map background comes from the internet.
- The finished page contains exact coordinates, including home, and its `thumbs/` folder holds real previews of their photos. Before they share the page folder or put it online, warn them. The share card PNG and a screen recording are the safe things to post.
- `--private` (or `?private` in the URL) blurs every photo in the page, for screen sharing and reels.

## Steps

The script is `scripts/atlas.py` inside this skill's folder. Always call it by its full path, `python3 "<skill folder>/scripts/atlas.py" ...` (written as `atlas.py` below), so it works from any directory. Use a work folder next to the photos, for example `<photos>/../photo-atlas-work`.

1. **Get the folder.** If they do not have one yet:
   - iPhone with a Mac: in Photos select the photos → File → Export → Export Unmodified Original (keeps location).
   - iCloud.com: select → download → "Unmodified Original". Check the scan result: some downloads lose location.
   - Google Photos: Google Takeout → Photos → unzip. The location sits in `.json` files next to each photo; the scan reads them.
   - WhatsApp photos, screenshots and Instagram saves have no location. They are counted and skipped.
2. **Scan:** `atlas.py scan "<folder>" --work "<work>"`
   Tell them how many photos have a location, how many were skipped and why, and the date range. If it reports merged items, say that Live Photo videos, duplicates and burst shots were merged so each moment counts once.
3. **Analyze:** `atlas.py analyze --work "<work>"` (add `--year 2026` for one year, or `--home "lat,lon"` if home is guessed wrong).
   Read the printed HOME, TOTAL, STATES, RECORDS, TRIPS and PLACE LABELS lines. Running it again keeps the names already written for trips whose dates did not change.
4. **Name things:** edit `<work>/names.json`.
   - Each trip: a short human `name` ("Ladakh by bike", "Goa"), a `sub` line, and `mode` (`car`, `bike`, `bus`, `train`, `trek`, `flight` or `road`). Flights are detected; for road trips ask the person how they travelled if it matters.
   - `places`: go through the PLACE LABELS list and fix labels that look wrong. Keys must match a label exactly, including a leading "near ". Examples: `{"Merak": "Pangong Tso"}` when a village stands in for the famous lake beside it, `{"near Manikaran": "Kheerganga"}` for a trek camp the gazetteer lacks, or an odd official spelling. Use the position and height printed with each label to judge.
   - `title`: short, like "My 2026". The share card already adds "in photos · where I went".
   - `home`: the city name.
5. **Build:** `atlas.py build --work "<work>" --out "<work>/atlas"` (add `--private` to blur photos by default).
6. **Check:** `atlas.py check --work "<work>" --out "<work>/atlas"` and look at the three screenshots it lists. It prints the browser used and any page errors. The overview should show India at night with warm photo lights and lit-up states; the trip view (the trip with the highest photo) should show 3D terrain, a glowing route and photo cards; the share card should show the poster.
7. **Open it** (`open "<work>/atlas/index.html"` on a Mac) and tell them what to try:
   - click a trip (its panel has a day-by-day log; click a day to fly there), a record or a state; **Play my year** for the cinematic run; **Share card** for the PNG; **Hide photos** to blur.
   - URL options: `?skip` (no intro), `?private`, `?play`, `?share`, `?trip=t4`, `?record=highest|farthest|busiest|longest|top|air`.

## Requirements

- Python 3, standard library only.
- To read HEIC photos and videos on a Mac it compiles a small reader with `swiftc` (Xcode Command Line Tools: `xcode-select --install`). If `exiftool` is installed it is used first, on any system. Without either, only JPEG files can be read.
- Photo previews use `sips` (built into macOS) or `ffmpeg`.
- A Chrome-family browser for `check` screenshots (optional).

## How the numbers work

See `references/method.md` for home detection, trip splitting, flight detection, distance, states and records, and their limits. In short: home is where photos exist on the most days; a trip is a run of photos more than 40 km from home; a jump of over 150 km faster than 220 km/h (or over 700 km with no photos between) is a flight; distance is the sum of hops between photos in time order, so it is an estimate.
