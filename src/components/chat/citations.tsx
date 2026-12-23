import type { Citation } from "@/lib/events";

/**
 * Splits an answer on `[CODE]` markers. Only codes the API returned as citations become
 * Citation parts; any other bracketed text stays text, so the UI never invents a source.
 */
export function splitCitations(text: string, citations: Citation[]): Array<string | Citation> {
  const parts: Array<string | Citation> = [];
  let last = 0;
  for (const m of text.matchAll(/\[([^[\]\n]+)\]/g)) {
    const hit = citations.find((c) => c.code === m[1]);
    if (!hit) continue;
    if (m.index > last) parts.push(text.slice(last, m.index));
    parts.push(hit);
    last = m.index + m[0].length;
  }
  if (last < text.length) parts.push(text.slice(last));
  return parts;
}

/**
 * The model writes light markdown. Show **bold**, `code` and "- " list markers as type, not
 * syntax; everything else stays text (React escapes it, so no HTML from the model renders).
 * shortcut: a marker pair split by a citation code stays raw; use a markdown parser if that shows up.
 */
function inline(text: string, key: number) {
  return text.split(/(\*\*[^*\n]+\*\*|`[^`\n]+`)/).map((t, j) =>
    t.startsWith("**") && t.endsWith("**") && t.length > 4 ? (
      <strong key={`${key}-${j}`}>{t.slice(2, -2)}</strong>
    ) : t.startsWith("`") && t.endsWith("`") && t.length > 2 ? (
      <code key={`${key}-${j}`} className="font-mono text-[0.9em]">
        {t.slice(1, -1)}
      </code>
    ) : (
      t
    ),
  );
}

export function CitedText({
  text,
  citations,
  onOpen,
}: {
  text: string;
  citations: Citation[];
  onOpen: (c: Citation) => void;
}) {
  return (
    <p className="max-w-[72ch] whitespace-pre-wrap">
      {splitCitations(text.replace(/^[-*] (?=\S)/gm, "• "), citations).map((part, i) =>
        typeof part === "string" ? (
          inline(part, i)
        ) : (
          <button
            key={i}
            type="button"
            onClick={() => onOpen(part)}
            aria-label={`Open source ${part.code}, ${part.filename}`}
            className="mx-0.5 inline-flex min-h-6 items-center border border-mandatory px-1 align-baseline font-mono text-xs text-mandatory hover:bg-mandatory hover:text-white"
          >
            {part.code}
          </button>
        ),
      )}
    </p>
  );
}
