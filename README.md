# TG0903442 — Hybrid predictive prefetch and content-aware bit allocation

**Personalized Streaming Without the Bandwidth Cost** · TECHgium 10th edition (L&T Technology Services), Digital Platforms

Team: Piyush Patnaik, Vegulla Kaushik, Prabhat Patro · Faculty mentor: Sushanta Meher (CSE), Centurion University of Technology and Management, Bhubaneswar

Default adaptive streaming only watches bandwidth. It prefetches segments the viewer may skip, and it treats a static talking head and a fast detailed scene identically. This project also watches the viewer and the scene:

- **Module 1 — watch probability.** Each segment carries P(watch). Auto mode starts from the four logged lab sessions (the talking-head opening was watched in half of them; the later scenes were watched in all of them) and then folds in play, seek, and pause from this browser. Linear and skip-heavy profiles are explicit presets. A seek that leaves prefetched bytes unwatched shortens the look-ahead and lowers confidence.

The hosted page paces every named trace in a service worker, so default ABR and the joint policy share that link. The large number uses a precomputed VMAF and SSIM for the exact segment and rung that was played, divided by every downloaded byte. It is not a new full-frame encode of that playback. Lab rows are that full-frame pass. The joint rule stays inside the measured throughput, so a slow trace pulls the rung down. `3 runs, both policies` reports the mean and spread of VMAF per MB and of stall time. The skip session waits until 3.2 seconds before jumping, so prefetch that nobody watches is counted.
- **Module 2 — content-aware bit allocation.** Scene complexity is estimated offline per segment from constant-quality encode size. Simple scenes are capped at 0.9 Mbps in balanced mode (probe VMAF 85.8, vs 93.8 at the top rung); complex scenes target the top rung subject to a buffer-derived cap that can override, so bits are reallocated toward hard scenes rather than spent uniformly. Nothing is re-encoded during playback — the policy only selects among already-encoded DASH rungs, so it fits a normal origin + CDN.

Preference modes (Quality / Balanced / Data saver) move the simple-scene cap, complex-scene floor and look-ahead, personalising delivery to the viewer's data plan. Ablation policies (content-aware only, prefetch only) isolate each module's contribution.

## Results

Same 24-second title, same recorded trace (10 Mbps for 0.9 s, then 2 Mbps), auto profile and balanced mode. Baseline is dash.js default ABR. Primary metric: full-frame VMAF on frames actually played, divided by every media and init byte, including prefetch nobody watched and a segment the seek aborts after the service worker has fetched it. Byte totals are the origin log. Five repeats of each cell are in `runs/repeat-summary.json`. The means below match those repeats. Spread is the population standard deviation.

| Session | Policy | VMAF | Stall | Bytes |
|---|---|---:|---:|---:|
| Linear | Default ABR | 90.81 ± 0.01 | 1.94 ± 0.02 s | 6.99 ± 0.00 MB |
| Linear | Joint | 85.92 ± 0.00 | 0.26 ± 0.00 s | 4.63 ± 0.00 MB |
| Skip | Default ABR | 89.53 ± 0.00 | 6.59 ± 0.01 s | 6.99 ± 0.00 MB |
| Skip | Joint | 82.99 ± 0.00 | 5.61 ± 0.03 s | 4.46 ± 0.00 MB |

On this build the stall comparison is stable. Skip baseline does not wander between 5.31 s and 6.59 s from run to run. That older 5.31 s figure was a different pass of the player. Joint stall stays near 5.6 s, which is lower than this baseline and still a long stall in a 24 s clip. QoE below is the harsher reading.

One of those runs, scored in full, is the detail table. Hosted runs can still differ because Vercel adds real network delay under the same service-worker trace.

| Session | Policy | Downloaded | Mean VMAF | SSIM | VMAF / MB | QoE | Stall | TTFF |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Linear | Default ABR | 6.99 MB | 90.79 | 0.9883 | 12.99 | 88.7 | 2.00 s | 85 ms |
| Linear | Joint policy | 4.63 MB | 85.92 | 0.9840 | **18.54 (+42.7%)** | 85.6 | **0.27 s** | 115 ms |
| Skip to hard scene | Default ABR | 6.99 MB | 89.53 | 0.9864 | 12.81 | 81.0 | 6.59 s | 103 ms |
| Skip to hard scene | Joint policy | 4.46 MB | 83.04 | 0.9801 | **18.61 (+45.3%)** | 75.8 | **5.63 s** | 120 ms |

On the linear session the joint policy uses about 34% fewer bytes and stalls less. On the skip session it uses about 36% fewer bytes and leads on VMAF per MB. The older skip/baseline cell was 4.95 MB and 15.98 VMAF/MB because it did not count `chunk-3-00004.m4s`, which the seek aborted after the worker had downloaded it. This table counts that segment (6.99 MB in both the origin log and `score.py`). The ablation cells below were re-recorded with this trace and this byte accounting, except skip / prefetch-only, which Chrome closed before the run finished. That cell is omitted rather than filled from the old pass.

ML target VMAF is a separate measurement, not a replacement for the joint headline. The same trace and mode, one run each:

| Session | Policy | Downloaded | Mean VMAF | SSIM | VMAF / MB | Stall | TTFF |
|---|---|---:|---:|---:|---:|---:|---:|
| Linear | ML target VMAF | 3.89 MB | 84.81 | 0.9831 | 21.82 | 0 s | 117 ms |
| Skip to hard scene | ML target VMAF | 4.29 MB | 82.59 | 0.9796 | 19.26 | 4.95 s | 113 ms |

That ML table is one playback of the earlier random forest, before the safety margin. It is not the headline. Six of the twelve linear segments measured under 85 (82.2, 81.1, 81.7, 77.9, 84.5, 84.8). The trainer no longer keeps a model for a lower conditional shortfall. That average only counts misses, so it shrinks when a model misses easy segments by a few points and grows again as those misses disappear. On the committed CSVs the reproducible previous best is hist gradient boosting: rung accuracy 0.566, VMAF MAE 10.81, 1.13 extra rungs when it aimed too high. `rd_blend` (version 2) is the model that beats both the class rule and the size-only regressor on rung accuracy, VMAF error, and extra rungs together: accuracy 0.690, MAE 8.68, 0.84 extra rungs. The median out-of-fold residual is -0.14 VMAF, so the flat 8.46 subtraction is not applied. The 75th percentile of over-prediction is 5.18 and is recorded as `overpredictP75`. The policy stays labelled experimental. Mean played VMAF on that older linear run was 84.8, under the target, and that playback has not been re-recorded with version 2.

A combined score sits next to the ratio: QoE = mean VMAF − 25 × (stall seconds / played seconds). On the single runs above it is 88.7 for linear baseline, 85.6 for linear joint, 81.0 for skip baseline and 75.8 for skip joint. The skip joint still gives up about 6.5 VMAF, and a 5 to 6 second stall in a 24 second clip remains a visible weakness. The ratio does not hide that.

## Equal VMAF

Forcing one rung for the whole title, using the precomputed segment scores and the real file sizes:

| Choice | Mean VMAF | Downloaded |
|---|---:|---:|
| Always 0.4 Mbps | 56.69 | 1.26 MB |
| Always 0.9 Mbps | 78.94 | 2.78 MB |
| Always 1.6 Mbps | 88.62 | 4.93 MB |
| Always 2.4 Mbps | 92.80 | 7.36 MB |

At the joint run's measured VMAF, that curve would use 4.33 MB on the linear session and 3.69 MB on the skip session. The joint run used 4.63 MB and 4.46 MB. So at equal VMAF the joint policy does not save bytes against a fixed rung. It saves bytes against default ABR by landing at a lower VMAF (about 5 points linear, about 6.5 points skip).

Across every rung, mean VMAF and the 10th percentile are 88.2 / 69.0 for simple segments, 81.3 / 48.5 for medium, and 66.5 / 26.7 for complex. The complex tail is the part a mean hides.

Media licences are in `CREDITS.md`. The code licence is `LICENSE`. Fresh viewers were not recruited. The inverted profile in the page is a deliberately wrong prior for that test, not a learned model. Extra titles and hls.js are not in this tree. BOLA-only and throughput-only are selectable policies. The stable, constrained and degrading traces are on the trace menu.

Ablation runs (same scripted profile, auto/balanced, single fresh run per cell, scored with libvmaf against the rebuilt mezzanine) isolate each module:

| Session | Policy | Downloaded | VMAF | VMAF/MB | Stall |
|---|---|---:|---:|---:|---:|
| Linear | Default ABR | 6.99 MB | 90.79 | 12.99 | 2.00 s |
| Linear | Prefetch only | 6.99 MB | 90.81 | 12.99 | 3.55 s |
| Linear | Content-aware only | 4.87 MB | 87.10 | 17.90 | 0 s |
| Linear | Joint | 4.63 MB | 85.92 | 18.54 | 0.27 s |
| Skip | Default ABR | 6.99 MB | 89.53 | 12.81 | 6.59 s |
| Skip | Content-aware only | 4.87 MB | 85.61 | 17.60 | 0.01 s |
| Skip | Joint | 4.46 MB | 83.04 | 18.61 | 5.63 s |

Content-aware allocation still does most of the byte reduction. Prefetch alone matched default ABR on bytes and stalled longer. Joint's extra VMAF/MB on the skip session comes with the 5.6 s stall. BOLA-only and throughput-only are in the policy menu and were not part of this table. The stable, constrained and degrading traces are in the trace menu and were not given their own five-run table. There is still one demo title. hls.js was not added. Ten to twenty new viewers were not collected. The inverted profile is the wrong-prior control, not a learned watch model.

## Install dependencies

The demo needs only Python 3.9+ and a browser — no pip packages (`requirements.txt` documents this). For A/B recording and scoring, install everything and verify:

```bash
npm ci                            # dashjs + puppeteer-core (Node.js 18+). Does not rebuild media.
python3 scripts/check_deps.py     # checks Python, Node, npm packages,
                                  # Chrome/Chromium and ffmpeg libx264/libvmaf
```

Chrome/Chromium is a system install (set `CHROME_PATH` if it is not in a standard location); ffmpeg with libx264 and libvmaf is only needed to rebuild the ladder or re-score, not for the demo.

## Run the demo

Only Python 3 and a browser are needed; the encoded ladder and recorded results are in the repo.

```bash
git clone https://github.com/guguluP/techgium-tg0903442.git
cd techgium-tg0903442
python3 server/origin.py
```

Open http://127.0.0.1:8765/ and choose session, policy, viewer profile, preference mode and network trace, then Run. The segment grid shows scene class, P(watch), fetched rung and bytes; the metrics row shows downloaded and unwatched bytes, look-ahead, confidence, stall and time to first frame. The local origin paces every media byte with the selected trace (recorded, stable, constrained, degrading or fluctuating).

Trace selection applies to the local origin only; a static hosted copy plays the same ladder unpaced and shows the recorded score table.

## Reproduce the A/B runs and score

```bash
npm ci
node scripts/run_ab.js            # four runs: linear/skip x baseline/joint
ABLATION=1 node scripts/run_ab.js # also records content-only and prefetch-only
python3 scripts/score.py
```

`run_ab.js` drives headless Chrome/Chromium (set `CHROME_PATH` if it is not in a standard location) and records player and byte logs under `runs/`. `PROFILE`, `MODE` and `TRACE` environment variables replay the runs for a viewer profile, preference mode or network trace under suffixed run IDs, so variant runs never overwrite the canonical logs. `score.py` scores only the canonical four runs by default; pass explicit run IDs to score ablation or variant runs into `runs/variant-summary.json`. (On Windows PowerShell, set environment variables with `$env:ABLATION="1"` style syntax.)

Scoring needs the reference mezzanine and an ffmpeg built with libvmaf. The mezzanine is gitignored; rebuild it and the ladder from the open source clips with:

```bash
python3 scripts/prepare.py
```

`npm run rebuild` is the same command. It is not an install hook: a script named `prepare` would run on `npm ci` and overwrite `public/media`. Re-running it re-downloads the source clips and re-encodes, so do not run it over a demo copy you are about to present — the committed ladder and `runs/summary.json` are the evaluated artefacts. If `models/complexity_vmaf.joblib` is present, `prepare.py` also writes `predVmaf` on each segment and keeps `segmentScores` and `watchPrior`. Without the model file it leaves the CRF class rules in place.

## Module 2 ML scene complexity

The browser does not run a model. Offline scripts predict each segment's VMAF at the four rungs, and the `ml` policy fetches the lowest rung whose prediction meets the mode target (balanced 85, quality 90, saver 75 until those last two are tuned on validation clips). Bandwidth and buffer caps, Module 1, and the class-rule fallback stay as they are.

`models/complexity_vmaf.joblib` is `rd_blend` version 2, trained on 21 public 720p SDR clips and 122 two-second segments. It does not treat the four rungs as four unrelated regressions. Encode size is passed as log(bytes) and log(bytes) squared, because constant-quality size is the strong complexity signal, and spatial detail, motion, edges and luma are the part that still moves VMAF after size is accounted for. A distance-weighted 8-neighbour model is blended with extra trees, and the four predictions are forced to rise with bitrate. The same five clip-wise folds score every candidate in `scripts/train_complexity.py`.

| Model | Rung accuracy at VMAF 85 | VMAF MAE | Extra rungs |
|---|---:|---:|---:|
| CRF class mean | 0.370 | 16.64 | 1.64 |
| Size-only forest | 0.349 | 11.74 | 1.12 |
| Random forest | 0.473 | 9.65 | 1.15 |
| Hist gradient boosting | 0.566 | 10.81 | 1.13 |
| RD blend (adopted) | **0.690** | **8.68** | **0.84** |

That is 12 points of rung accuracy over the previous reproducible model and 32 points over the class rule, with about 20 percent less VMAF error and about a quarter fewer wasted rungs. A perfect chooser still sits 5.81 VMAF under the target on average, because 25 of the 122 segments never reach 85 even at 2.4 Mbps. The blend's average shortfall on every segment is 6.29, against 6.23 for hist gradient boosting and 8.29 for the size-only forest. The older README figures of 55 percent and a 15.0 shortfall do not reproduce from the committed CSVs. `complexityModel.version` is `2`. The hosted `web/content.json` still carries version 1 `predVmaf` until `prepare.py` is run against the mezzanine. HDR, Dolby Vision, and 4K were not labelled.

```bash
python3 -m venv .venv-ml && . .venv-ml/bin/activate
pip install -r requirements-ml.txt
python3 scripts/features.py --self-check
python3 scripts/build_dataset.py --limit 2 --max-segments 4   # full run omits --limit
python3 scripts/features.py work/dataset/<clip>/mezz.mp4       # or a joined features.csv
python3 scripts/train_complexity.py
ML=1 node scripts/run_ab.js
python3 scripts/score.py linear-ml skip-ml
```

`train_complexity.py` keeps a model only when clip-wise rung accuracy, VMAF error, and extra rungs all beat both the CRF-class rule and a regressor trained on CRF size alone. Conditional shortfall is still reported, but it is not the adoption score. The 4K ladder is not in this tree; it waits on those measured 720p results. Phase 6 in the plan stays a separate branch.

## Picture and metadata

The 24-second 720p title is built from open test clips: Akiyo (Xiph derf, talking head), Jellyfish (jell.yfish.us, detailed scene) and Sintel (Blender Foundation, CC-BY, high motion). It is twelve 2-second segments with a four-rung ladder (0.4 / 0.9 / 1.6 / 2.4 Mbps). Scene class is estimated from constant-quality encode size per segment; a single-segment-per-class VMAF probe sets the rung guide in `web/content.json`.

## Scope and limits

Build 1 is video on demand for one title. It does not re-encode during playback, and it is not a recommender or ad-insertion system — it personalises delivery of a title the viewer already chose. Current limits: one short title, a heuristic watch prior rather than a learned model, and a fixed ladder. Next steps are repeated-run evaluation across more titles and recorded mobile traces, a learned watch-probability model with a title retention-curve prior, per-title encoding ladders with resolution switching, and edge-cache simulation.
