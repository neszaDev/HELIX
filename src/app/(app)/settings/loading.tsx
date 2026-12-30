import { SlowNotice } from "@/components/SlowNotice";
import { Skeleton } from "@/components/ui/skeleton";

export default function Loading() {
  return (
    <div aria-busy="true" aria-label="Loading settings" className="mx-auto grid w-full max-w-3xl gap-8">
      <SlowNotice />
      <Skeleton className="h-8 w-32" />
      {Array.from({ length: 2 }, (_, i) => (
        <div key={i} className="grid gap-4 border-t border-rule pt-4">
          <Skeleton className="h-3 w-20" />
          <Skeleton className="h-10 max-w-md" />
          <Skeleton className="h-10 max-w-md" />
        </div>
      ))}
    </div>
  );
}
