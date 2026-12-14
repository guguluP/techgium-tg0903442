#!/bin/sh
set -eu
mkdir -p public/runs
cp web/index.html web/app.js web/policy.js web/pace-sw.js \
  web/dash.all.min.js web/dash.all.min.js.LICENSE.txt \
  web/content.json web/trace.json web/poster.jpg web/favicon.svg \
  web/robots.txt web/sitemap.xml public/
cp runs/summary.json public/runs/summary.json
