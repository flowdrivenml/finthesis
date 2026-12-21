# Build inspection

## Historical build inspection

The Instances table uses `build_inventory.scan` and `build_inventory.detail`
through the joined disk worker. The reader projects local receipts without
importing Workshop. `build_views.py` formats the allowlisted fields. Each
row key joins the store kind and full assessment digest. Keep shortened
identifiers confined to display columns.

A detail response must match the current project root, page generation,
selected row and latest detail request. A return visit to the same build
still invalidates earlier work. The monitor pauses registry probes while
either local area is active and requests a fresh check on returning to a connected area.
