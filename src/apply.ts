import type { DiveContextLike, DivePlugin, SkillV1, ToolRuntimeJson, ToolRuntimeServiceV1 } from "@dive/contracts";
import { SK } from "@dive/contracts";
import { SVAF_TOOLS } from "./tools.js";
import { createSvafSkill, SVAF_PLUGIN_ID, SVAF_SKILL_ID, SVAF_SKILL_PATH } from "./skill.js";

type SkillRegistration = {
  readonly id: string;
  readonly name: string;
  readonly description: string;
  readonly source_path: string;
  readonly aliases: readonly string[];
  readonly keywords: readonly string[];
};

type SkillsService = {
  registerSkill(skill: SkillRegistration): (() => void | Promise<void>) | void;
};

type SkillSlotAuthority = {
  registerSkill(registration: { pluginId: string; skill: SkillV1 }): (() => void | Promise<void>);
};

/**
 * Mount the SVAF contribution: T4 tools on `SK.tools` plus the T1 skill on
 * `SK.skills` / `SK.skill`. Registration is tolerant of a missing optional
 * service so the plugin never takes down its own capability plane; the tools
 * service is the one hard requirement (no tools ⇒ nothing to contribute).
 */
export const apply: DivePlugin["apply"] = async (ctx: DiveContextLike, _config: unknown, scope) => {
  const tools = ctx.get(SK.tools) as ToolRuntimeServiceV1 | undefined;
  if (!tools || typeof tools.register !== "function") throw new Error("SVAF_TOOL_RUNTIME_REQUIRED");
  for (const tool of SVAF_TOOLS) {
    scope.track(tools.register(tool.spec, (args: ToolRuntimeJson) => tool.handler(args)));
  }

  const skills = ctx.get(SK.skills) as SkillsService | undefined;
  if (skills && typeof skills.registerSkill === "function") {
    scope.track(
      skills.registerSkill({
        id: SVAF_SKILL_ID,
        name: "SVAF Video Reader",
        description:
          "Read any video as AI text: convert a URL or local file into a token-efficient .svaf.json, then summarize, search, seek, and export scenes without decoding pixels.",
        source_path: SVAF_SKILL_PATH,
        aliases: ["svaf", "video-reader", "semantic-video", "read-video"],
        keywords: [
          "read video", "watch video", "video summary", "transcript", "subtitles",
          "youtube", "facebook reel", "tiktok", "screen text", "OCR video",
          "token reduction", "svaf", "video index", "seek video",
        ],
      }),
    );
  }

  const skillSlot = ctx.get(SK.skill) as SkillSlotAuthority | undefined;
  if (skillSlot && typeof skillSlot.registerSkill === "function") {
    scope.track(skillSlot.registerSkill({ pluginId: SVAF_PLUGIN_ID, skill: createSvafSkill() }));
  }
};
