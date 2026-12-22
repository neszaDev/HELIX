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
      {splitCitations(text, citations).map((part, i) =>
        typeof part === "string" ? (
          part
        ) : (
          <button
            key={i}
            type="button"
            onClick={() => onOpen(part)}
            aria-label={`Open source ${part.code}, ${part.filename}`}
            className="mx-0.5 inline-flex min-h-6 items-center border border-mandatory px-1 align-baseline font-mono text-xs text-mandatory snap hover:bg-mandatory hover:text-white"
          >
            {part.code}
          </button>
        ),
      )}
    </p>
  );
}
