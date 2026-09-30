import type { EvidenceV1, SkillCtx, SkillPhaseOutput, SkillPhaseSpec, SkillV1 } from "@dive/contracts";

/**
 * T1 skill contribution: the read-only methodology that teaches the model when
 * and how to use the SVAF tools (ingest → summarize/search/seek/scenes/prompt).
 * The markdown body lives at `skills/svaf-video-reader/SKILL.md`.
 */

export const SVAF_PLUGIN_ID = "@dive/svaf-video-reader";
export const SVAF_SKILL_ID = "dive.svaf-video-reader";
export const SVAF_SKILL_PATH = "skills/svaf-video-reader/SKILL.md";

export const SVAF_PHASES: readonly SkillPhaseSpec[] = [
  { id: "read", requires: [], gate: "either", maxDurationMs: 3_600_000 },
];

const evidence: EvidenceV1 = {
  id: "artifact:svaf:skill",
  kind: "artifact",
  summary: "SVAF video-reading methodology at skills/svaf-video-reader/SKILL.md",
  reference: SVAF_SKILL_PATH,
};

export function createSvafSkill(): SkillV1 {
  return {
    id: SVAF_SKILL_ID,
    version: "1.0.0",
    phases: SVAF_PHASES,
    async preconditions(ctx: SkillCtx) {
      if (!ctx.goal.trim()) return { ok: false, reason: "E_SVAF_GOAL_REQUIRED" };
      return { ok: true };
    },
    async invoke(ctx: SkillCtx, phaseId: string): Promise<SkillPhaseOutput> {
      const phase = SVAF_PHASES.find((candidate) => candidate.id === phaseId);
      if (!phase) throw new Error(`E_SVAF_UNKNOWN_PHASE:${phaseId}`);
      return {
        phaseId,
        artifact: {
          schema: "dive.svaf.phase/v1",
          pluginId: SVAF_PLUGIN_ID,
          skillId: SVAF_SKILL_ID,
          sourceSkillPath: SVAF_SKILL_PATH,
          phaseId,
          goal: ctx.goal,
          instructions:
            "Read skills/svaf-video-reader/SKILL.md. To read a video: call dive.svaf_ingest with the URL/path, " +
            "then use dive.svaf_summarize / dive.svaf_search / dive.svaf_seek / dive.svaf_scenes / dive.svaf_to_prompt " +
            "on the returned svaf_path. Prefer ingest with skip_vision for a fast transcript, then re-ingest only if " +
            "visual understanding is required. Never fabricate on-screen or transcript content the tools did not return.",
          gate: phase.gate,
          requires: phase.requires,
        },
        artifactSchema: "dive.svaf.phase/v1",
        evidence: [evidence],
        proposedNextPhase: null,
      };
    },
  };
}
