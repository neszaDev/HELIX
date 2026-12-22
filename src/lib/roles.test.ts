import { describe, expect, it } from "vitest";

import { canManageDocuments } from "./roles";

const me = (role: string, is_demo: boolean) => ({ user: { role }, organization: { is_demo } });

describe("canManageDocuments", () => {
  it("is only for admins outside the demo", () => {
    expect(canManageDocuments(me("ADMIN", false))).toBe(true);
    expect(canManageDocuments(me("ADMIN", true))).toBe(false);
    expect(canManageDocuments(me("EMPLOYEE", false))).toBe(false);
    expect(canManageDocuments(me("EMPLOYEE", true))).toBe(false);
  });
});
