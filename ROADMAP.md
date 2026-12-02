# Cat Cafeteria Monitor — Implementation Roadmap

This roadmap goes with [SPEC.md](SPEC.md). Each phase has a goal, a task list, and an **exit criterion**. Don't start the next phase until the current one's exit criterion is met. Phases 0–4 are the core system. Phases 5–8 are hardening and the future goals.

---

## Phase 0 — Feasibility spike

**Goal:** Test the riskiest assumptions before building any services.

- [x] Enable RTSP on the Indoor Cam 2K in the eufy app and note the stream URL format and credentials.
- [x] Open the stream with `ffplay` or VLC, then from Python (OpenCV or PyAV). Check resolution, frame rate, and how the stream behaves when the camera switches to IR.
- [x] Leave a script grabbing 1 fps for 24 h. Record how often the stream drops and how long reconnects take.
- [x] Hand-pick sample frames: cats at each bowl, day and IR, plus empty scenes.
- [x] Run a pretrained YOLO model on the samples. Check that it detects cats at the bowls in day and IR from overhead. Note any false negatives (for example the black cat in IR).
- [x] On empty (cat-free) frames, day and IR, test zone detection. Try the standard YOLO "bowl" class, and YOLO-World with prompts such as "bowl", "pet food bowl", "pitcher", "water pitcher", "jug" and "handle". Start with a low confidence threshold and look at what comes back before tuning anything. Check that both bowls and the pitcher are found with stable boxes, and note false detections. Expect the bowls to be the easy part: the pitcher decides which detector you need.
- [x] Measure consistency, not just one-off success: run detection on 20–30 cat-free frames per lighting condition, and check that each object is found in nearly all of them with steady boxes.
- [ ] If YOLO-World can't reliably find the pitcher, test OWLv2's image-guided detection: crop the pitcher from one day frame and one IR frame, use those crops as queries, and repeat the consistency test.
- [x] Move a bowl and confirm the detected box follows it.
- [ ] Crop 15–30 images per cat (day and IR) by hand and compute embeddings with one or two candidate models (DINOv2, CLIP).
- [ ] Measure how well the embeddings separate the cats with nearest-neighbor accuracy, split by day and IR. Try averaging over several crops from the same visit.

**Exit criterion:** RTSP works reliably enough, cat detection works in both lighting conditions, both bowls and the pitcher are detected reliably on empty frames in both lighting conditions, and the embedding approach does clearly better than chance (33%) in IR. If any of these fail, revisit the spec before going on. If only the pitcher fails with YOLO-World, use OWLv2 for it. If OWLv2 also fails, plan to use a manual override for the pitcher.

**Decisions to record:** cat detector model and size, zone detector and prompts, embedding model, sample rate, and a starting day/IR accuracy baseline.

---

## Phase 1 — Capture, detect, and log visits (no cat ID)

**Goal:** Get an end-to-end pipeline that records "a cat visited food/water from T1 to T2".

### 1a. Infrastructure (native, no Docker)
- [ ] Install Postgres and create the `cafeteria` database and user.
- [ ] Install `nats-server` with JetStream enabled, and create the `CAFETERIA` stream.
- [ ] Set up the Python project layout: one package per service, plus a shared package for config, models, and event schemas. Use a dependency manager such as `uv`.
- [ ] Load config: a TOML or YAML file plus environment variables for secrets.
- [ ] Set up schema migrations (for example Alembic) and create the `cat`, `zone`, and `visit` tables.

### 1b. Capture service
- [ ] Read the RTSP stream and sample at the configured rate.
- [ ] Write frames to the spool directory with timestamp filenames, using atomic writes (write a temp file, then rename).
- [ ] Reconnect with exponential backoff and log any gaps.
- [ ] Clean up the spool by maximum age or size.

### 1c. Zone discovery (in the analyzer)
- [ ] Run the zone detector (chosen in Phase 0) on cat-free frames at startup and on the refresh interval. Map "bowl" to `food` and "pitcher" to `water`.
- [ ] Require a detection to appear consistently across several cat-free frames before it updates a zone.
- [ ] Match new boxes to existing zones by overlap so zone IDs stay stable. Update the box when a zone moves beyond the move threshold.
- [ ] Keep a missing zone active for the configured time, then mark it inactive.
- [ ] Compare against the expected counts (2 food, 1 water) and include a layout warning when they don't match.
- [ ] Apply any manual overrides from config.
- [ ] Persist the current zones so the analyzer starts with them after a restart, and publish `cafeteria.zones.updated` on any change.
- [ ] Save the frame each zone update came from, for the dashboard's zones view.

### 1d. Analyzer (detection + visits)
- [ ] Batch loop: every N minutes, process spooled frames newer than the last checkpoint.
- [ ] Run detection, filter to the cat class, apply a confidence threshold.
- [ ] Assign zones using an overlap test between each cat's bounding box and the current zone boxes (expanded by the zone margin). Record the zone box on the visit.
- [ ] Track with a simple IoU tracker inside each zone, so two cats at once stay separate.
- [ ] Segment visits: open, extend, close after a 30 s gap, drop visits shorter than the minimum.
- [ ] Persist tracker and open-visit state, plus the checkpoint, so visits survive batch boundaries and analyzer restarts.
- [ ] Publish `cafeteria.visit.completed` with a stable event ID.

### 1e. Storage service (consumer only)
- [ ] Set up a durable JetStream consumer that does an idempotent insert of each visit and acks only after the DB commit.
- [ ] Consume `cafeteria.zones.updated` and upsert the `zone` table.
- [ ] Add a minimal HTTP API: `GET /visits` and `GET /zones`. FastAPI or similar.

**Exit criterion:** Over a full day, compare logged visits against footage you check by hand (or a sample of it). You should find at least 95% of real visits over 10 s, with start and end within about 5 s. Tune thresholds until you get there. Also move a bowl during the day and confirm the zone follows it within one refresh interval, with no visits lost.

---

## Phase 2 — Cat identification

**Goal:** Attach a probability for each cat to every visit.

- [ ] Enrollment tool: pick crops from saved frames and assign them to a cat and lighting condition. Store them in the image store and the `reference_image` table, with embeddings.
- [ ] Detect lighting per frame (day vs IR). IR frames are close to grayscale, so a color-saturation check is a simple heuristic.
- [ ] Define the identifier interface (input: visit crops plus lighting; output: probabilities for each cat plus `unknown`), and implement the embedding backend.
- [ ] Scoring: compare each crop's similarity to each cat's reference set (same lighting first), combine across the visit's frames, and turn the result into probabilities (for example a softmax with a temperature). Report `unknown` when the best similarity is below a threshold.
- [ ] Choose a representative thumbnail for the visit (for example the sharpest or largest crop) and save it.
- [ ] Add `probabilities`, `predicted_cat_id`, `confidence`, `thumbnail_path`, and `model_version` to the event and the `visit` table.
- [ ] Evaluation script: run the identifier on a labeled hold-out set and report accuracy by lighting, a confusion matrix, and a calibration (reliability) chart. Tune the temperature so confidence is well calibrated.

**Exit criterion:** Accuracy and calibration are measured and written down, and they're good enough that you trust the review queue to catch the rest.

---

## Phase 3 — Dashboard

**Goal:** Show the data in a browser on the home network.

- [ ] API: `GET /cats`, `GET /stats/daily`, `GET /thumbnails/{id}`, and filters on `GET /visits`.
- [ ] Choose a frontend approach. Server-rendered templates with a light charting library keeps it all in Python. A small SPA is the other option.
- [ ] Daily timeline view: one row per cat, food and water visits as bars on a 24 h axis.
- [ ] Daily totals view: visit count and total minutes per cat, food and water shown separately.
- [ ] Trends view: daily totals over weeks, per cat.
- [ ] Zones view: the latest cat-free frame with current zone boxes drawn on it, and the layout warning if there is one.
- [ ] Show the confidence for each visit, and visually separate low-confidence or unknown visits.

**Exit criterion:** You can answer "how often and how long did each cat eat and drink yesterday, and this month?" from the dashboard.

---

## Phase 4 — Review loop and retention

**Goal:** Let human corrections improve accuracy over time.

- [ ] `GET /review-queue`: unreviewed visits below the confidence threshold, newest first.
- [ ] `POST /visits/{id}/review`: confirm, reassign, reject, or flag "two cats".
- [ ] Dashboard review page showing the thumbnail, probabilities, and action buttons. Keyboard shortcuts make it faster.
- [ ] Promotion: confirmed or corrected visit crops are added to the reference set (with lighting tag and embedding).
- [ ] Reports use the reviewed cat ID when one exists.
- [ ] Retention job: delete unreviewed thumbnails older than 7 days. Never delete reference images.
- [ ] Re-run the Phase 2 evaluation from time to time to track how accuracy improves as the reference set grows.

**Exit criterion:** The review queue shrinks over time, and measured accuracy goes up.

---

## Phase 5 — Hardening

- [ ] Run each service as a `systemd` user service with restart on failure.
- [ ] Add structured logging and a `/health` endpoint per service, showing last frame time, last batch time, and consumer lag.
- [ ] Show a dashboard banner when capture or analysis is stale, for example "No frames since 14:02". This is a passive indicator, not a notification.
- [ ] Set up scheduled `pg_dump` backups and a backup of the reference image store.
- [ ] Add tests: unit tests for visit segmentation (gaps, minimum length, batch boundaries, overlapping cats), zone matching (small moves, large moves, missing objects, extra detections) and the scoring math, and an integration test from NATS to Postgres.

---

## Phase 6 — Phone and remote access

- [ ] Make the dashboard layout responsive.
- [ ] Remote access through a private network (for example Tailscale) rather than exposing ports.
- [ ] If you ever expose the dashboard publicly, add authentication to the HTTP API first.

---

## Phase 7 — Port to Rust

Port one service at a time, keeping the NATS subjects, event JSON schema, and HTTP API exactly the same, so each port can be swapped in without touching the other services.

- [ ] **Storage service first.** It's the best fit: plain I/O with no ML. Candidate crates: `axum`, `sqlx`, `async-nats`, `serde`.
- [ ] **Capture service second.** RTSP through `ffmpeg` bindings or GStreamer (`gstreamer-rs`).
- [ ] **Analyzer: optional and last.** The ML ecosystem is in Python. If you port it, you could export the models to ONNX and use the `ort` crate.
- [ ] Before switching over, run the Python and Rust versions side by side and compare their outputs.

---

## Phase 8 — Cloud deployment

- [ ] Containerize the services now (this was deferred until here).
- [ ] Keep **capture at home**, and have it push frames or batches to object storage (S3-compatible) instead of a local spool.
- [ ] Run the analyzer on a cloud host (GPU if needed, CPU if fast enough for batches every few minutes).
- [ ] Use managed Postgres and hosted or self-run NATS, with TLS and credentials everywhere.
- [ ] Optional: implement the cloud vision-LLM identifier backend and compare it with the embedding approach on your evaluation set.
- [ ] Watch costs: storage, egress, and inference.
