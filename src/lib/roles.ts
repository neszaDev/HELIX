type SessionLike = { user: { role: string }; organization: { is_demo: boolean } };

/** Upload, retry and delete: admins only, and never in the shared read-only demo org. */
export const canManageDocuments = (me: SessionLike) =>
  me.user.role === "ADMIN" && !me.organization.is_demo;
