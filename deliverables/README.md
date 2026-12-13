# Curated release bundle

This folder contains the verified game and pack exports, review-derived audio that passed pack clearance, and a complete notes-free review page when its required assets are available. The [generation benchmark](benchmark/) contains separate review samples with unknown game and pack rights and its own acceptance evidence. The release curation script regenerates this folder from release evidence.

- `MANIFEST.json` records SHA-256 hashes for every other file in this folder.
- `SUPPRESSED.json` lists review renders blocked by pack rights and review pages omitted because required files were missing.
- `report.md` contains the evidence report, OPEN reasons, listening notes present in evidence, curation size, and suppression reasons.
- `exports/game/` and `exports/pack/` contain separately verified export trees.

Pack clearance applies to every asset contributing to a standalone render. Game permission does not grant pack permission. Bundle size is informational; curation warns above 100 MB and does not refuse on size.
