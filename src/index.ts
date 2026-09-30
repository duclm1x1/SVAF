export { SVAF_TOOLS } from "./tools.js";
export type { SvafTool } from "./tools.js";
export {
  createSvafSkill,
  SVAF_PHASES,
  SVAF_PLUGIN_ID,
  SVAF_SKILL_ID,
  SVAF_SKILL_PATH,
} from "./skill.js";
export { apply } from "./apply.js";
export { pythonDir, resolvePython, runSvafCli, svafCliPath } from "./python-runner.js";
export type { SvafRunResult } from "./python-runner.js";

import type { DivePlugin } from "@dive/contracts";
import { SK } from "@dive/contracts";
import manifest from "../dive-plugin.json" with { type: "json" };
import { apply } from "./apply.js";

const plugin: DivePlugin = {
  manifest,
  inject: {
    required: [],
    optional: [SK.tools, SK.skills, SK.skill],
    contributes: [],
  },
  apply,
};

export default plugin;
