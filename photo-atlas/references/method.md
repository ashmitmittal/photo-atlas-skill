# How Photo Atlas works out the numbers

All of this runs in `scripts/atlas.py` on the person's computer.

## Reading photos

- Reader order: `exiftool` if installed, then the macOS ImageIO/AVFoundation reader (`scripts/readmeta.swift`, compiled once into the work folder), then a built-in JPEG EXIF parser.
- Time: `DateTimeOriginal` plus `OffsetTimeOriginal`. Without an offset, photos inside India use IST and others use a rough offset from longitude. Videos use their embedded QuickTime creation date, never the file date (copying a file changes the file date).
- Google Takeout: when a photo has no GPS of its own, `geoDataExif` or `geoData` from the `.json` sidecar is used. `0, 0` placeholders are ignored.
- Skipped: screenshots (PNG without a camera, or "Screenshot" in the name or comment), files without a location, files without a date.

## Analysis

- **In the air:** GPS altitude above 6,200 m. These photos are excluded from states, the highest-photo record and trip routes, and shown as "highest overall".
- **Home:** the ~11 km grid cell with photos on the most distinct days; home radius 40 km. Named after the nearest city of 100,000+ people within 25 km.
- **Trips:** photos outside the home radius, in time order. A trip ends after 6 hours back home or a 48-hour gap between away photos. Trips with fewer than 5 photos or under 2 hours are dropped.
- **Flights:** a hop between consecutive photos of more than 150 km that is faster than 220 km/h, or more than 700 km with no photos between.
- **Distance:** the sum of hops between consecutive photos, skipping hops inside the home radius. Ground hops over 15 km are multiplied by 1.15 for road curves; flights use the straight great-circle distance. It is an estimate and depends on how often photos were taken.
- **Places:** photos are grouped in ~3 km cells and named from the bundled GeoNames list. Order of preference: a mountain pass within 6 km, a glacier within 5 km, a city of 100,000+ within 10 km, a lake, waterfall, beach, camp, cape or fort within 2.5 km, then the best town, village or railway station within 12 km by distance and size (unpopulated hamlets count as 1.5 km farther), else "near" the closest one within 40 km. A short list of old or official spellings is swapped for the common name (Cape Comorin → Kanyakumari, Pololem → Palolem). Anything else odd is fixed in `names.json`.
- **States:** point-in-polygon against the bundled Survey-of-India-based state boundaries (36 states and UTs).
- **Records:** highest ground photo, highest in the air, farthest from home, busiest day, longest day on the road (hops under 60 km only), most photographed place outside home, golden-hour share (within 45 minutes of local sunrise or sunset, computed from the photo's position and date).

## Data and credits

- `assets/india-states.geojson`, `assets/india-outline.geojson`: DataMeet India community, CC BY 4.0, based on Survey of India boundaries.
- `assets/places.tsv.gz`: GeoNames (geonames.org), CC BY 4.0. India places with population 2,000+ or with alternate names, villages in sparse areas, railway stations, passes, lakes, waterfalls, forts, beaches, capes, glaciers, peaks, hills, camps and tehsils; world cities of 15,000+. Three famous places missing from GeoNames were added by hand (Tanglang La, Kheerganga, Palolem Beach).
- Map tiles at view time: NASA GIBS VIIRS Black Marble, Esri World Imagery, AWS Terrain Tiles.
