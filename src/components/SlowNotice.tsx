"use client";

import { useEffect, useState } from "react";

import { Sign } from "@/components/signs/Sign";

/** Free-tier databases sleep; after 1.5 s of loading, say why it is slow (DESIGN_BRIEF §12). */
export function SlowNotice() {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => setSlow(true), 1500);
    return () => clearTimeout(t);
  }, []);
  return (
    <p role="status" className="min-h-6 text-sm text-ink-muted">
      {slow && <Sign kind="running" label="Waking the database…" />}
    </p>
  );
}
