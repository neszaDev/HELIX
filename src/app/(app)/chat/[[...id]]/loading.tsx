import { SlowNotice } from "@/components/SlowNotice";
import { Skeleton } from "@/components/ui/skeleton";

export default function Loading() {
  return (
    <div aria-busy="true" aria-label="Loading the conversation" className="grid gap-6 min-[1200px]:grid-cols-[minmax(0,1fr)_380px]">
      <div className="grid max-w-[72ch] content-start gap-6">
        <SlowNotice />
        <Skeleton className="ml-auto h-12 w-2/3" />
        <Skeleton className="h-24 w-full" />
        <Skeleton className="ml-auto h-12 w-1/2" />
      </div>
      <div className="hidden content-start gap-4 border-l border-rule pl-4 min-[1200px]:grid">
        <Skeleton className="h-6 w-40" />
        <Skeleton className="h-2 w-full" />
        {Array.from({ length: 3 }, (_, i) => (
          <Skeleton key={i} className="h-16 w-full" />
        ))}
      </div>
    </div>
  );
}
