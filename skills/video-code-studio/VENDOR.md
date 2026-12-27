# Vendored: Video Code Studio skill

- **Upstream:** https://github.com/zhenbai123/GPT-code-video-skills
- **Commit pinned:** `7121f95bd0263069c0042e6fc35d5059f602c75e` (main, 2026-12-27)
- **License:** MIT (see `LICENSE` in this folder; copyright zhenbai123)
- **Vendored on:** 2026-12-27
- **Files copied unmodified:** `SKILL.md`, `README.md`, `LICENSE`, `guides/`,
  `scripts/`, `data/`, `i18n/` (`.git` and caches excluded). The only added
  file is this `VENDOR.md`.

SVAF wraps this skill in `python/svaf_codevideo.py` and exposes it through
`svaf codevideo ...` and the MCP tools `svaf_codevideo_analyze` /
`svaf_codevideo_search`. See `docs/CODE-VIDEO.md`.

To update: replace the files above from a newer upstream commit, update the
pinned commit here, and rerun `pytest -q test/test_codevideo.py`.
