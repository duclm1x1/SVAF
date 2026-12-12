# SVAF as a Dive-Agent plugin

This repository is a **Dive-Agent plugin** that simultaneously ships a **T4
tool** surface and a **T1 skill**.

> The plugin currently exposes the legacy v1 tools. For v2 indexes, coverage,
> sound, fusion and the one-call `svaf_read` context, use the MCP server or CLI;
> the plugin is a compatibility adapter, not the canonical v2 surface.

| Contribution | Slot | What it adds |
|---|---|---|
| 8 tools | `dive.tools` | `svaf_ingest`, `svaf_summarize`, `svaf_search`, `svaf_seek`, `svaf_scenes`, `svaf_to_prompt`, `svaf_list`, `svaf_info` |
| 1 skill | `dive.skills`, `dive.skill` | `svaf-video-reader` methodology (`skills/svaf-video-reader/SKILL.md`) |

**Tier:** `T4_TOOL` — the plugin registers in-process tools on `SK.tools` via
`ToolRuntimeServiceV1`. The tools shell out to the bundled Python
(`python/svaf_cli.py`); effects still execute only through Dive's canonical tool
runtime.

## Manifest

`dive-plugin.json` (V3):

```jsonc
{
  "manifest_schema": "dive.plugin-manifest/v3",
  "id": "@dive/svaf-video-reader",
  "tier": "T4_TOOL",
  "entry": "dist/index.js",
  "contributes": ["dive.tools", "dive.skills", "dive.skill"],
  "permissions": ["subprocess.spawn:python", "fs.read", "fs.write", "net.egress:*"]
}
```

## Build inside the Dive harness

The TypeScript imports `@dive/contracts`, `@dive/context`, and `@dive/plugins`
(workspace packages), so build it inside the harness:

```powershell
# copy/symlink this package into the harness
#   DiveAgent/packages/svaf-video-reader
cd 'E:\AI\DiveAgent-Harness v2\DiveAgent'
pnpm.cmd --filter @dive/svaf-video-reader build
node scripts/plugin-digests.mjs        # writes the bundleDigest into dive-plugin.json
```

Register it as a bundled canonical plugin in
`cli/src/terminal/runtime/boot/journal-bundled-plugins.ts` and rebuild the
runtime:

```powershell
pnpm.cmd --filter @dive/cli compile:terminal
```

## Install as a user plugin

A built package (with `dist/`, `python/`, `skills/`, `dive-plugin.json`) can be
dropped into the user plugin root:

```
~/.dive/plugins/svaf-video-reader/
```

Dive discovers plugins from `${homeDir}/.dive/plugins/` (see
`packages/plugins/src/base.ts`).

## Tool arguments

| Tool | Required | Optional |
|---|---|---|
| `dive.svaf_ingest` | `input` | `output_dir`, `skip_vision`, `force` |
| `dive.svaf_summarize` | `svaf_path` | — |
| `dive.svaf_search` | `svaf_path`, `query` | `search_type`, `max_results` |
| `dive.svaf_seek` | `svaf_path`, `timestamp_ms` | — |
| `dive.svaf_scenes` | `svaf_path` | — |
| `dive.svaf_to_prompt` | `svaf_path` | — |
| `dive.svaf_list` | — | — |
| `dive.svaf_info` | `svaf_path` | — |

## Effect classification

- `svaf_ingest`: `reversible_mutation`, `approval_gated: true`,
  `replay_class: verify_before_replay` (it downloads, decodes, writes a file).
- All other tools: `read_only`, `replay_class: safe`.

## Requirements

`SVAF_PYTHON` selects the interpreter (default `python`); `ffmpeg`/`ffprobe`
must be on PATH; install `requirements.txt`.
