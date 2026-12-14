# TG0903442 — Hybrid predictive prefetch and content-aware bit allocation

Local dash.js demo and score for one on-demand title. The joint policy has two modules:

- Module 1 keeps a watch probability for each segment. It starts from a title prior, then updates from play and seek. A seek that leaves bytes unwatched shortens the look-ahead.
- Module 2 picks an already-encoded rung. Simple scenes stay on the cheapest rung that holds their VMAF. Complex scenes take a higher rung when the buffer can pay for it. Nothing is re-encoded.

The baseline is dash.js with its default ABR and a 12 second buffer. Both play the same title through the same recorded throughput trace.

Score: mean VMAF on frames that were actually played, divided by every media byte downloaded, including prefetch nobody watched. SSIM, stall time, and time to first frame are reported beside it.

## Run

```bash
cd techgium-tg0903442
python3 scripts/prepare.py
node scripts/run_ab.js
python3 scripts/score.py
python3 server/origin.py
```

Open http://127.0.0.1:8765/ after the score step to watch a session and read the table. `run_ab.js` drives four runs: linear and skip-to-the-hard-scene, each with default ABR and the joint policy.

The hosted page plays the same ladder from a CDN and shows the recorded score table. The VMAF-per-megabyte numbers come from the local origin, which paces every media byte with the recorded throughput trace.

## Picture

The 24 second title is built from open test clips: Akiyo (Xiph derf), Jellyfish (jell.yfish.us), and Sintel (Blender Foundation, CC-BY). Scene class comes from a constant-quality encode of each two-second segment.

Build 1 is video on demand. It does not re-encode during playback, and it is not a recommender.
