# Photo Atlas

Turn your photos into an interactive 3D map and replay your trips, month by month.

## Quick start

Open [Claude Code](https://claude.com/claude-code) on your laptop and paste this one line.

```text
Install the photo-atlas skill from https://github.com/ashmitmittal/photo-atlas-skill, ask me for my photos folder, then build and open my 3D travel map.
```

When Claude asks, drag your photos folder into the chat and press Enter. Use original photos with location data.

[Need help getting your photos?](#use) · [Setup and requirements](#install)

![Overview: the year on a night globe](docs/overview.jpg)

![A trip in 3D, with photos where they were taken and the day-by-day log](docs/trip.jpg)

*Screenshots use sample data: an invented 2026 camera roll with AI-generated example photos.*

## What the page has

- Scan intro, then the year replayed month by month: photos drop onto the globe, routes draw themselves, states light up and the kilometre counter climbs
- Trips found automatically, each with a 3D satellite view, the route, your photos standing on the map, an altitude profile and a **day-by-day log** (where you went, km, photos, highest point; click a day to fly there)
- Totals: kilometres on the ground and in the air, flights, nights away, states and UTs out of 36
- Records: highest photo, farthest from home, busiest day, longest day on the road, most photographed place, highest in the air, share of golden-hour photos
- **Play my year**: a cinematic run through every trip, made for screen recording
- **Share card**: a 9:16 poster PNG
- **Hide photos**: blurs every photo, for screen sharing and recordings
- One HTML file plus a folder of small previews, no account and no API key

![Hide photos on, one day of a trip selected](docs/day.jpg)

<img src="docs/share-card.jpg" alt="Share card" width="270">

## Install

You need [Claude Code](https://claude.com/claude-code), Python 3.9 or newer and an internet connection for the map background. On a Mac, reading HEIC photos and videos needs the Xcode Command Line Tools (`xcode-select --install`). On other systems, install [ExifTool](https://exiftool.org/). Google Chrome is optional; with it the skill can screenshot the finished page to check it.

For manual installation, run these commands in your terminal.

```bash
git clone https://github.com/ashmitmittal/photo-atlas-skill.git
mkdir -p ~/.claude/skills
cp -r photo-atlas-skill/photo-atlas ~/.claude/skills/
```

## Use

Export your photos to a folder first:

- **iPhone and Mac:** in Photos, select the photos, then File → Export → Export Unmodified Original.
- **Google Photos:** use Google Takeout, then unzip. The location is in the `.json` file next to each photo, and the skill reads it.
- **iCloud.com:** download as "Unmodified Original". Some downloads lose location; the scan tells you how many photos have it.

Then start Claude Code and ask in plain words:

```
Make a photo atlas from ~/Pictures/Export 2026
```

```
Map where I've been this year from this folder and show how many states I've covered.
```

Claude scans the folder, works out your trips, names them, builds the page and opens it. A year of photos takes a minute or two.

Photos forwarded on WhatsApp, screenshots and Instagram saves carry no location, so they are counted and skipped.

## How it works

- **The engine** (`photo-atlas/scripts/atlas.py`, `readmeta.swift` and `assets/template.html`) does the mechanical part on your computer: reads each photo's location, date and altitude, merges Live Photo videos, edited copies and bursts, finds home and trips, detects flights, measures distance, checks states against the boundary map, names places from a bundled offline place list, picks preview photos and builds the page. It is plain Python with no packages to install.
- **Claude** supplies the judgement in one small file, `names.json`: a good name for each trip ("Ladakh by bike"), how you travelled, and fixes for place labels that look wrong.

`photo-atlas/references/method.md` explains every rule and its limits. Distances are estimates: they come from the hops between photos, so they depend on how often you took pictures.

## Privacy

- Photos are read on your computer and never uploaded. Only the map tiles come from the internet.
- The finished page contains the exact positions of your photos, including home. Share the share card or a screen recording rather than the HTML file, and do not put the page online unless you are fine with that.

## Status

Built and tested on macOS with Claude Code on a 1,316-file sample camera roll (iPhone HEIC and JPEG photos, Live Photos, WhatsApp images, screenshots) and on a small real iPhone export. It has not been tested on Windows, on Linux, with a full Google Takeout or in the Claude apps.

## Data and credits

- Map rendering: [MapLibre GL JS](https://maplibre.org/)
- Night Earth: NASA Black Marble (VIIRS) through [NASA GIBS](https://earthdata.nasa.gov/gibs)
- Satellite imagery: Esri World Imagery (Esri, Maxar, Earthstar Geographics). Esri's terms apply; for commercial or heavy use, use your own key or another source.
- Terrain: Mapzen Terrain Tiles on AWS Open Data
- India state boundaries: [DataMeet India](https://github.com/datameet/maps) community, CC BY 4.0, based on Survey of India
- Place names: [GeoNames](https://www.geonames.org/), CC BY 4.0
- Fonts: Doto, Inter and JetBrains Mono from Google Fonts

## Licence

MIT. See [LICENSE](LICENSE).
