import type { components } from "@/lib/api/schema";

type Chunk = components["schemas"]["ChunkOut"];

/** Chunks grouped under their page, each with its index and size, as retrieval sees them. */
export function ChunkList({ code, chunks }: { code: string; chunks: Chunk[] }) {
  const pages = new Map<number | null, Chunk[]>();
  for (const c of chunks) pages.set(c.page_number, [...(pages.get(c.page_number) ?? []), c]);
  return (
    <div className="grid gap-8">
      {[...pages].map(([page, items]) => (
        <section key={page ?? "none"} aria-labelledby={`page-${page ?? "none"}`}>
          <h3 id={`page-${page ?? "none"}`} className="mb-2 font-mono text-xs font-bold">
            {page == null ? "No page" : `p.${page}`}
          </h3>
          <ol className="divide-y divide-rule border-y border-rule">
            {items.map((c) => (
              <li
                key={c.id}
                id={`p${page ?? 0}-c${c.chunk_index}`}
                className="grid scroll-mt-20 gap-2 py-3 target:bg-wash md:grid-cols-[11rem_1fr] md:gap-6"
              >
                <p className="grid content-start font-mono text-xs">
                  <a href={`#p${page ?? 0}-c${c.chunk_index}`} className="font-bold hover:underline">
                    {code} {page == null ? "" : `p.${page} `}#{c.chunk_index + 1}
                  </a>
                  <span className="text-ink-muted">
                    <span className="tabular">{c.token_count}</span> tokens
                  </span>
                </p>
                <p className="max-w-[75ch] text-sm whitespace-pre-wrap">{c.content}</p>
              </li>
            ))}
          </ol>
        </section>
      ))}
    </div>
  );
}
