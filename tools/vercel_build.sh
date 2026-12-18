#!/bin/sh
# Vercel's build (vercel.json buildCommand; Vercel caps that field at 256 characters, so the steps live here).
python3 tools/tri.py build || { echo 'DEPLOY STOPPED: tools/tri.py build failed, so the site would show stale data. See the build log above.' >&2; exit 1; }
python3 tools/public_check.py || { echo 'DEPLOY STOPPED: a public file holds something private (see the list above). Nothing was published.' >&2; exit 1; }
