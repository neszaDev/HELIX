import { SlowNotice } from "@/components/SlowNotice";
import { Skeleton } from "@/components/ui/skeleton";

export default function Loading() {
  return (
    <div aria-busy="true" aria-label="Loading evaluations" className="mx-auto grid w-full max-w-[1440px] gap-6">
      <SlowNotice />
      <Skeleton className="h-8 w-40" />
      <Skeleton className="h-11 w-48" />
      <div className="divide-y divide-rule border-y border-rule">
        {Array.from({ length: 5 }, (_, i) => (
          <div key={i} className="flex h-10 items-center gap-4 px-3">
            <Skeleton className="h-4 w-24" />
            <Skeleton className="h-4 flex-1" />
          </div>
        ))}
      </div>
    </div>
  );
}
