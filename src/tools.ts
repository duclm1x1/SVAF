import type { ToolRuntimeJson, ToolRuntimeRegistrationSpec } from "@dive/contracts";
import { runSvafCli } from "./python-runner.js";

/**
 * SVAF tool surface for Dive.
 *
 * Eight tools map 1:1 onto `python/svaf_cli.py` sub-commands:
 * one ingest (write-class, approval-gated) and seven read-only queries.
 * Every tool returns the parsed SVAF JSON on success and an explicit typed
 * error object on failure — never a silent empty result.
 */

export interface SvafTool {
  readonly spec: ToolRuntimeRegistrationSpec;
  readonly handler: (args: ToolRuntimeJson) => Promise<ToolRuntimeJson>;
}

function asString(args: ToolRuntimeJson, key: string): string | undefined {
  const value = args[key];
  return typeof value === "string" && value.length > 0 ? value : undefined;
}

function asBool(args: ToolRuntimeJson, key: string): boolean {
  return args[key] === true;
}

function asNumber(args: ToolRuntimeJson, key: string): number | undefined {
  const value = args[key];
  return typeof value === "number" && Number.isFinite(value) ? value : undefined;
}

function failure(tool: string, result: Awaited<ReturnType<typeof runSvafCli>>): ToolRuntimeJson {
  return {
    ok: false,
    tool,
    status: "error",
    code: result.code,
    error: (result.stderr || result.stdout || "svaf_cli produced no output").trim().slice(0, 2000),
    hint: "Ensure Python and the SVAF requirements are installed (pip install -r requirements.txt).",
  };
}

async function callCli(tool: string, argv: readonly string[], opts?: { timeoutMs?: number }): Promise<ToolRuntimeJson> {
  const result = await runSvafCli(argv, opts);
  if (!result.ok) return failure(tool, result);
  return { ok: true, tool, status: "success", result: result.json ?? { output: result.stdout.trim() } };
}

const INGEST_SPEC: ToolRuntimeRegistrationSpec = {
  canonical_id: "dive.svaf_ingest",
  aliases: ["svaf_ingest", "svaf_ingest_video", "svaf-convert", "svaf_converter"],
  description:
    "SVAF: convert any video (YouTube/Facebook/TikTok/Instagram/X/Vimeo/HLS/DASH/direct URL or a local file) " +
    "into a compact, AI-queryable .svaf.json at 97-99% token reduction vs raw pixels. Run this first for a video, " +
    "then query it with the other svaf_* tools.",
  category: "media",
  contract_version: "dive.svaf.tool/v1",
  input_schema: {
    type: "object",
    properties: {
      input: { type: "string", description: "Video URL or local file path to ingest." },
      output_dir: { type: "string", description: "Directory for the .svaf.json (defaults to SVAF_OUTPUT_DIR)." },
      skip_vision: { type: "boolean", description: "Skip AI vision; transcript + OCR only (faster, cheaper)." },
      force: { type: "boolean", description: "Re-convert even if a cached .svaf.json exists." },
    },
    required: ["input"],
    additionalProperties: false,
  },
  effect_class: "reversible_mutation",
  approval_gated: true,
  replay_class: "verify_before_replay",
  requires_receipt: false,
};

const READ_ONLY = {
  effect_class: "read_only",
  approval_gated: false,
  replay_class: "safe",
  requires_receipt: false,
} as const;

const FILE_INPUT_SCHEMA = {
  type: "object",
  properties: {
    svaf_path: { type: "string", description: "Path to a .svaf.json, or a previously-ingested video URL/path." },
  },
  required: ["svaf_path"],
  additionalProperties: false,
} as const;

const RAW_SVAF_TOOLS: readonly SvafTool[] = [
  {
    spec: INGEST_SPEC,
    handler: async (args) => {
      const input = asString(args, "input");
      if (!input) return { ok: false, tool: "svaf_ingest", status: "error", error: "input is required" };
      const argv = ["ingest", input];
      const outputDir = asString(args, "output_dir");
      if (outputDir) argv.push("--output-dir", outputDir);
      if (asBool(args, "skip_vision")) argv.push("--skip-vision");
      if (asBool(args, "force")) argv.push("--force");
      return callCli("svaf_ingest", argv);
    },
  },
  {
    spec: {
      canonical_id: "dive.svaf_summarize",
      aliases: ["svaf_summarize", "svaf_summary"],
      description: "SVAF: return a structured summary (scenes, timestamps, descriptions, tags, transcript) of an ingested video, under ~2k tokens.",
      category: "media",
      contract_version: "dive.svaf.tool/v1",
      input_schema: FILE_INPUT_SCHEMA,
      ...READ_ONLY,
    },
    handler: async (args) => {
      const svafPath = asString(args, "svaf_path");
      if (!svafPath) return { ok: false, tool: "svaf_summarize", status: "error", error: "svaf_path is required" };
      return callCli("svaf_summarize", ["summarize", svafPath]);
    },
  },
  {
    spec: {
      canonical_id: "dive.svaf_search",
      aliases: ["svaf_search", "svaf_search_video"],
      description: "SVAF: search an ingested video by keyword across visual tags, transcript, and on-screen text.",
      category: "media",
      contract_version: "dive.svaf.tool/v1",
      input_schema: {
        type: "object",
        properties: {
          svaf_path: { type: "string", description: "Path to a .svaf.json or previously-ingested video URL/path." },
          query: { type: "string", description: "Keyword to search for." },
          search_type: { type: "string", enum: ["all", "visual", "transcript", "text"], description: "Where to search." },
          max_results: { type: "integer", description: "Max matching events (1-50)." },
        },
        required: ["svaf_path", "query"],
        additionalProperties: false,
      },
      ...READ_ONLY,
    },
    handler: async (args) => {
      const svafPath = asString(args, "svaf_path");
      const query = asString(args, "query");
      if (!svafPath || !query) return { ok: false, tool: "svaf_search", status: "error", error: "svaf_path and query are required" };
      const argv = ["search", svafPath, query];
      const searchType = asString(args, "search_type");
      if (searchType) argv.push("--type", searchType);
      const max = asNumber(args, "max_results");
      if (max !== undefined) argv.push("--max", String(max));
      return callCli("svaf_search", argv);
    },
  },
  {
    spec: {
      canonical_id: "dive.svaf_seek",
      aliases: ["svaf_seek", "svaf_seek_video"],
      description: "SVAF: return the event active at a timestamp (plus neighbours) in an ingested video.",
      category: "media",
      contract_version: "dive.svaf.tool/v1",
      input_schema: {
        type: "object",
        properties: {
          svaf_path: { type: "string", description: "Path to a .svaf.json or previously-ingested video URL/path." },
          timestamp_ms: { type: "integer", description: "Timestamp in milliseconds from video start." },
        },
        required: ["svaf_path", "timestamp_ms"],
        additionalProperties: false,
      },
      ...READ_ONLY,
    },
    handler: async (args) => {
      const svafPath = asString(args, "svaf_path");
      const ts = asNumber(args, "timestamp_ms");
      if (!svafPath || ts === undefined) return { ok: false, tool: "svaf_seek", status: "error", error: "svaf_path and timestamp_ms are required" };
      return callCli("svaf_seek", ["seek", svafPath, String(ts)]);
    },
  },
  {
    spec: {
      canonical_id: "dive.svaf_scenes",
      aliases: ["svaf_scenes", "svaf_list_scenes"],
      description: "SVAF: list all scenes of an ingested video as a compact, navigable index.",
      category: "media",
      contract_version: "dive.svaf.tool/v1",
      input_schema: FILE_INPUT_SCHEMA,
      ...READ_ONLY,
    },
    handler: async (args) => {
      const svafPath = asString(args, "svaf_path");
      if (!svafPath) return { ok: false, tool: "svaf_scenes", status: "error", error: "svaf_path is required" };
      return callCli("svaf_scenes", ["scenes", svafPath]);
    },
  },
  {
    spec: {
      canonical_id: "dive.svaf_to_prompt",
      aliases: ["svaf_to_prompt"],
      description: "SVAF: export an ingested video as a compact <video_content> block ready to paste into an LLM prompt.",
      category: "media",
      contract_version: "dive.svaf.tool/v1",
      input_schema: FILE_INPUT_SCHEMA,
      ...READ_ONLY,
    },
    handler: async (args) => {
      const svafPath = asString(args, "svaf_path");
      if (!svafPath) return { ok: false, tool: "svaf_to_prompt", status: "error", error: "svaf_path is required" };
      return callCli("svaf_to_prompt", ["to-prompt", svafPath, "--json"]);
    },
  },
  {
    spec: {
      canonical_id: "dive.svaf_list",
      aliases: ["svaf_list", "svaf_list_cached"],
      description: "SVAF: list cached .svaf.json files available for querying.",
      category: "media",
      contract_version: "dive.svaf.tool/v1",
      input_schema: { type: "object", properties: {}, additionalProperties: false },
      ...READ_ONLY,
    },
    handler: async () => callCli("svaf_list", ["list"]),
  },
  {
    spec: {
      canonical_id: "dive.svaf_info",
      aliases: ["svaf_info"],
      description: "SVAF: return the source + manifest metadata of an ingested video.",
      category: "media",
      contract_version: "dive.svaf.tool/v1",
      input_schema: FILE_INPUT_SCHEMA,
      ...READ_ONLY,
    },
    handler: async (args) => {
      const svafPath = asString(args, "svaf_path");
      if (!svafPath) return { ok: false, tool: "svaf_info", status: "error", error: "svaf_path is required" };
      return callCli("svaf_info", ["info", svafPath]);
    },
  },
];

/**
 * The plugin's bare name and the `svaf` alias belong to the **entry** tool only.
 * Dive surfaces a plugin's canonical tools when the capability plan selects that
 * plugin (`plugin:@dive/svaf-video-reader` → bare name `svaf-video-reader`) and it
 * matches a selected id against a tool's aliases. Aliases are globally unique in
 * the registry, so fanning the same alias onto every tool collides
 * (`alias_collision` → the whole plugin unmounts). The entry tool owns the alias.
 */
const COMMON_ALIASES = ["svaf-video-reader", "svaf"] as const;
const ENTRY_TOOL_ID = "dive.svaf_ingest";

export const SVAF_TOOLS: readonly SvafTool[] = RAW_SVAF_TOOLS.map((tool) => ({
  ...tool,
  spec: {
    ...tool.spec,
    aliases:
      tool.spec.canonical_id === ENTRY_TOOL_ID
        ? [...(tool.spec.aliases ?? []), ...COMMON_ALIASES]
        : [...(tool.spec.aliases ?? [])],
  },
}));
