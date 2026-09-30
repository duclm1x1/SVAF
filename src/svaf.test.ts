import { describe, expect, it } from "vitest";
import { SVAF_TOOLS } from "./tools.js";
import { createSvafSkill, SVAF_SKILL_ID } from "./skill.js";

describe("SVAF plugin surface", () => {
  it("exposes eight tools with unique canonical ids", () => {
    expect(SVAF_TOOLS).toHaveLength(8);
    const ids = SVAF_TOOLS.map((tool) => tool.spec.canonical_id);
    expect(new Set(ids).size).toBe(8);
    for (const id of ids) expect(id).toMatch(/^dive\.svaf_/);
  });

  it("approval-gates ingest and marks every query read-only", () => {
    const ingest = SVAF_TOOLS.find((tool) => tool.spec.canonical_id === "dive.svaf_ingest");
    expect(ingest?.spec.approval_gated).toBe(true);
    expect(ingest?.spec.effect_class).toBe("reversible_mutation");

    const queries = SVAF_TOOLS.filter((tool) => tool.spec.canonical_id !== "dive.svaf_ingest");
    expect(queries).toHaveLength(7);
    for (const tool of queries) {
      expect(tool.spec.effect_class).toBe("read_only");
      expect(tool.spec.approval_gated).toBe(false);
    }
  });

  it("returns an explicit error when a required argument is missing", async () => {
    const ingest = SVAF_TOOLS.find((tool) => tool.spec.canonical_id === "dive.svaf_ingest");
    const result = await ingest!.handler({});
    expect(result.ok).toBe(false);
    expect(result.status).toBe("error");
  });

  it("builds a one-phase skill that requires a goal", async () => {
    const skill = createSvafSkill();
    expect(skill.id).toBe(SVAF_SKILL_ID);
    expect(skill.phases).toHaveLength(1);
    const precondition = await skill.preconditions({ goal: "", stateRoot: "x" } as never);
    expect(precondition.ok).toBe(false);
  });
});
