import Link from "next/link";

import { formatDate } from "@/components/documents/format";
import type { components } from "@/lib/api/schema";
import { serverApi } from "@/lib/api/server";

type Page = components["schemas"]["ConversationPage"];

/** The last ten conversations, below the empty chat. Renders nothing when there are none. */
export async function RecentConversations() {
  const { items } = await serverApi<Page>("/conversations?limit=10");
  if (items.length === 0) return null;
  return (
    <nav aria-label="Recent conversations" className="mt-4 grid gap-2">
      <h2 className="text-sm font-semibold">Recent conversations</h2>
      <ul className="divide-y divide-rule border-y border-rule">
        {items.map((c) => (
          <li key={c.id}>
            <Link href={`/chat/${c.id}`} className="flex min-h-11 items-center justify-between gap-4 px-3 snap hover:bg-wash">
              <span className="truncate">{c.title || "Untitled"}</span>
              <span className="shrink-0 text-xs text-ink-muted tabular">{formatDate(c.updated_at)}</span>
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
