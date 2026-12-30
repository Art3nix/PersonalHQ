#!/usr/bin/env bash
# Run once after cloning to self-host all external assets.
# Requires: curl, node/npm (for Tailwind build)
set -e

STATIC="personalhq/static"
mkdir -p "$STATIC/js"

echo "── Downloading Lucide icons ──────────────────────────────────────────"
LUCIDE_VERSION="0.383.0"
curl -fsSL "https://unpkg.com/lucide@${LUCIDE_VERSION}/dist/umd/lucide.min.js" \
     -o "$STATIC/js/lucide.min.js"
echo "  ✓ lucide.min.js ($(du -h "$STATIC/js/lucide.min.js" | cut -f1))"

echo "── Downloading Chart.js ──────────────────────────────────────────────"
curl -fsSL "https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js" \
     -o "$STATIC/js/chart.min.js"
echo "  ✓ chart.min.js"

echo "── Downloading SortableJS ────────────────────────────────────────────"
curl -fsSL "https://cdn.jsdelivr.net/npm/sortablejs@1.15.2/Sortable.min.js" \
     -o "$STATIC/js/sortable.min.js"
echo "  ✓ sortable.min.js"

echo "── Building Tailwind CSS ─────────────────────────────────────────────"
npm install
npm run build:css
echo "  ✓ tailwind.css ($(du -h "$STATIC/css/tailwind.css" | cut -f1))"

echo ""
echo "All assets ready. Restart your server."
