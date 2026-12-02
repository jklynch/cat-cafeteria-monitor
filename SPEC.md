# Cat Cafeteria Monitor — High-Level Specification

## 1. Purpose

Track how often, and for how long, each of three cats eats and drinks throughout the day and night, using an overhead eufy camera. Store each visit as an event, and display the results on a web dashboard.

## 2. Scope

### In scope
- Continuous frame capture from one eufy Indoor Cam 2K over the local network.
- Detecting when a cat is at a **food** zone or the **water** zone, in day and infrared (night) conditions.
- Recording each **visit**: start, end, duration, zone type, and which cat it was. Cat ID is given as a probability for each cat.
- Saving a thumbnail for each visit so you can review it and correct it.
- A feedback loop: confirmed or corrected visits improve future identification.
- A web dashboard showing timelines, totals, trends, and a review queue.

### Out of scope (non-goals)
- Notifications or alerts of any kind, including "cat hasn't eaten in X hours".
- Estimating how much food or water was consumed.
- Telling the two food bowls apart in reports (both count as "food").
- Using the Tractive trackers or collars as a separate data source.
- Training a custom neural network. Only pretrained models are used.
- Containers in the first version. Services run directly on the host.

## 3. Environment and constraints

| Item | Detail |
|---|---|
| Camera | eufy Indoor Cam 2K, plugged in, overhead view of 2 food bowls and 1 water pitcher |
| Feeding area | Bowls and pitcher may be moved somewhat from time to time. Zones are detected automatically, not fixed. |
| Video access | RTSP stream (confirmed in Phase 0). No eufy cloud dependency. |
| Lighting | Daylight and infrared night vision (grayscale) |
| Cats | **Black**: short hair, short tail. **Gray**: long hair. **Tortoiseshell**: short hair, very slim. Best told apart by body and tail shape. |
| Concurrency | Two cats at the bowls at the same time is possible but rare |
| Compute | Laptop with GPU at first. Cloud later. |
| Latency | Results within a few minutes are fine |
| Languages | Python everywhere at first. Some services move to Rust later. |
| Access | Home network at first. Phone or remote access later. |

## 4. Architecture

```
 ┌─────────────┐   frames    ┌──────────────┐  visit events  ┌──────┐
 │  Capture    │ ──────────▶ │  Analyzer    │ ─────────────▶ │ NATS │
 │  (RTSP,     │ frame spool │  (detect,    │   (JetStream)  └──┬───┘
 │   ~1 fps)   │  on disk    │   track, ID) │                   │
 └─────────────┘             └──────┬───────┘                   ▼
                                    │ thumbnails        ┌────────────────┐
                                    ▼                   │ Storage service│
                             ┌────────────┐             │ - NATS consumer│◀──── HTTP ────┐
                             │ Image store│◀────────────│ - HTTP API     │               │
                             │ (thumbs,   │             └───────┬────────┘        ┌──────┴─────┐
                             │  reference)│                     ▼                 │ Dashboard  │
                             └────────────┘               ┌──────────┐            │ (browser)  │
                                                          │ Postgres │            └────────────┘
                                                          └──────────┘
```

### 4.1 Capture service
- Connects to the camera's RTSP stream and samples frames at a configurable rate (default 1 fps).
- Writes timestamped frames to a **frame spool** directory. The spool has a size or age cap, so old frames are deleted automatically.
- Reconnects automatically when the stream drops. The camera and RTSP connection are expected to be flaky.
- Should run on the home network even after other parts move to the cloud.

### 4.2 Analyzer
Runs in batches every few minutes over new spooled frames.
1. **Detection:** A pretrained object detector (for example YOLO, using the "cat" class) finds cats in each frame.
2. **Zone assignment:** A cat is "at" a zone when its bounding box overlaps the zone's current box (expanded by a margin) by more than a threshold. Zones come from zone discovery (§4.2.1). Each visit records the zone box it was matched against.
3. **Tracking:** A simple tracker (for example matching by IoU) follows each cat across frames, so two cats at once become two separate visits.
4. **Visit segmentation:** A visit opens when a tracked cat is in a zone. It closes when the cat has been absent for more than **30 s**. Visits shorter than **5–10 s** (configurable) are dropped. Tracking state carries over between batches, so a visit can span batch boundaries.
5. **Identification:** Crops of the cat from the visit's frames are turned into embeddings by a pretrained image model (for example DINOv2 or CLIP). These are compared to each cat's **reference set**, giving a probability for each cat plus an `unknown` probability. Combining evidence from all frames of the visit makes the result more stable than any single frame.
6. **Output:** A representative thumbnail is saved for the visit, and a `visit.completed` event is published to NATS.

Identification sits behind a pluggable interface, so a cloud vision-LLM backend could replace or supplement the embedding approach later.

### 4.2.1 Zone discovery
Food and water zones are found automatically, so moving a bowl or the pitcher needs no reconfiguration.
- **What gets detected:** An open-vocabulary detector (for example YOLO-World, OWLv2 or Grounding DINO) is prompted with text such as "bowl" and "pitcher". Detected bowls become `food` zones, and the detected pitcher becomes the `water` zone. Because the water is in a pitcher, the zone type comes from the object type, with no separate food-or-water classification step.
- **Detector choice:** YOLO-World (Ultralytics) is the first choice for all zones. If it can't reliably find the pitcher, **OWLv2** is the pitcher fallback, using **image-guided detection**: OWLv2 searches each frame for objects that look like reference crops of the actual pitcher (at least one day and one IR crop), with text prompts as a secondary signal. Bowls stay on YOLO-World. Both detectors sit behind the same zone-detector interface, and config selects which detector handles each zone type. OWLv2 is slower, but zone discovery runs on only a few frames per refresh, so speed isn't a concern.
- **When:** Only on frames with no cat detected, so a cat never hides a bowl or nudges it mid-visit. This runs at analyzer startup and then on a configurable interval (for example every 15 minutes).
- **Stability:** A detection updates a zone only after it appears consistently across several cat-free frames. New boxes are matched to existing zones by overlap, so a zone keeps its ID when it moves slightly. A zone that moves beyond a threshold gets an updated box, and later visits use the new position.
- **Missing objects:** If a bowl or the pitcher isn't detected, the last known zone stays active for a configurable time (for example 24 h) before it's marked inactive.
- **Expected layout:** Config states the expected counts (2 food, 1 water). If what's detected doesn't match, a passive warning is shown on the dashboard (not a notification).
- **Manual override:** Config can pin a zone's box or type if detection is unreliable for a particular object.
- **Output:** Zone changes are published to NATS as `cafeteria.zones.updated` and stored by the storage service.

### 4.3 Storage service
- **NATS consumer:** A durable JetStream consumer receives visit events and writes them to Postgres. It is idempotent: if the same event arrives twice, the event ID prevents a duplicate row.
- **HTTP API:** Read endpoints for the dashboard, plus write endpoints for review corrections.
- **Retention job:** Deletes thumbnails older than 7 days unless they have been confirmed or corrected. Those are promoted to the reference set and kept permanently.

### 4.4 Dashboard
- Served to a browser and backed by the storage service's HTTP API.
- Views:
  - **Daily timeline** for each cat (food and water visits on a 24 h axis).
  - **Daily totals** for each cat: visit count and total duration, food and water shown separately.
  - **Trends** over weeks.
  - **Zones:** the latest cat-free frame with current zone boxes drawn on it, plus any layout warning.
  - **Review queue**: low-confidence visits, each with its thumbnail and probabilities. Actions are confirm, reassign to another cat, mark "not a cat visit", or split (if two cats were merged).
- Usable on a phone later (responsive layout).

### 4.5 Reference set management
- A way to enroll reference images for each cat, both day and IR, aiming for 10–20 or more per lighting condition at first.
- Reference images are cropped from real camera frames, not phone photos, so they match the camera's angle and image quality.
- The set grows over time through review-queue confirmations.

## 5. Data model (initial)

- **cat**: `id`, `name`, `description`
- **zone**: `id`, `type` (`food` | `water`), `box`, `source` (`detected` | `manual`), `detector_confidence`, `first_seen_at`, `last_seen_at`, `active`
- **visit**: `id` (from the event ID), `zone_id`, `zone_type`, `zone_box` (snapshot at visit time), `started_at`, `ended_at`, `duration_s`, `predicted_cat_id` (nullable), `probabilities` (cat → p, including `unknown`), `confidence`, `review_status` (`unreviewed` | `confirmed` | `corrected` | `rejected`), `reviewed_cat_id` (nullable), `thumbnail_path`, `model_version`
- **reference_image**: `id`, `cat_id`, `path`, `lighting` (`day` | `ir`), `source` (`enrolled` | `review`), `embedding`, `created_at`

Optional: the `pgvector` extension for storing and querying embeddings in Postgres.

An effective cat for reporting is `reviewed_cat_id` if set, otherwise `predicted_cat_id`.

## 6. Interfaces

### NATS
- Subject: `cafeteria.visit.completed` (JetStream stream `CAFETERIA`)
- Payload (JSON): event ID, zone (ID, type, box), start and end times, duration, probabilities, thumbnail reference, model version, analyzer version.
- Subject: `cafeteria.zones.updated`
- Payload (JSON): the full current zone list (ID, type, box, source, confidence, last seen, active), the frame it came from, and a layout warning if the counts don't match.

### HTTP API (indicative)
- `GET /cats`, `GET /zones`
- `GET /visits?from=&to=&cat=&zone_type=&review_status=`
- `GET /stats/daily?from=&to=` (counts and durations per cat per zone type)
- `GET /review-queue`
- `POST /visits/{id}/review` (confirm, reassign, reject)
- `GET /thumbnails/{id}`

## 7. Configuration
- A single config file (TOML or YAML) for zone discovery (detector per zone type, prompts, pitcher reference crop paths, expected counts, refresh interval, match and move thresholds, zone margin, optional manual overrides), thresholds (overlap, minimum visit length, gap length, confidence for review), sample rate, paths, and NATS and Postgres connection settings.
- Secrets (RTSP credentials, DB password) come from environment variables, not the config file.
- File paths for the spool and image store go through a small storage abstraction, so they can move to object storage (S3-compatible) in the cloud.

## 8. Quality targets
- **Visit detection:** At least 95% of real eating and drinking visits longer than 10 s are detected, checked by hand against a sample of footage.
- **Visit timing:** Start and end are within about 5 s of reality.
- **Identification:** Top-1 accuracy is measured separately for day and IR on a labeled hold-out set. The target is to be set after the Phase 0 experiments.
- **Calibration:** The reported confidence should mean what it says. For example, visits shown at about 80% confidence should be correct about 80% of the time.
- **Reliability:** Recovers from camera or stream drops and service restarts without losing visits that have already been published.

## 9. Risks and open questions

| Risk | Mitigation |
|---|---|
| RTSP not available or unstable on this camera or firmware | Confirmed working in Phase 0. Capture reconnects on drops. |
| Pitcher not detected from overhead or in IR | Test prompts in Phase 0. Fall back to OWLv2 image-guided detection with reference crops. Keep last known zone. Manual override in config as a last resort. |
| Other objects detected as bowls, or a bowl missed | Expected-count check with a dashboard warning. Require consistent detections before updating. |
| A bowl is moved while a cat is using it | Zones only update from cat-free frames. Each visit stores the zone box it used. |
| Telling cats apart in IR is weak | Separate day and IR reference sets, combine evidence over the whole visit, use the review queue. Measure in Phase 0. |
| Gray long-hair and black look alike in IR | Body and tail shape features. Reviewed examples grow the reference set over time. |
| Overhead view hides tails or bodies at the bowl | Use frames from approach and departure as well as frames at the bowl. |
| Two cats overlapping in view | Tracker separates tracks. The review queue offers a "split" action. |
| Frame spool or thumbnails fill the disk | Spool cap and retention job |
| Moving to the cloud later | Capture stays at home and pushes frames. Storage abstraction and env-based config. |

## 10. Future
- Port the storage service and capture service to Rust.
- Cloud deployment with managed Postgres, hosted NATS, object storage, and a cloud inference host.
- Secure remote or phone access (for example Tailscale, or an authenticated public endpoint).
- An optional cloud vision-LLM identification backend.
