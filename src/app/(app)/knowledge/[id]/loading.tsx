import { SlowNotice } from "@/components/SlowNotice";
import { Skeleton } from "@/components/ui/skeleton";

export default function Loading() {
  return (
    <div aria-busy="true" aria-label="Loading document" className="mx-auto grid w-full max-w-[1440px] gap-8">
      <SlowNotice />
      <Skeleton className="h-5 w-24" />
      <div className="grid gap-4 border-b border-rule pb-6">
        <Skeleton className="h-8 w-80 max-w-full" />
        <Skeleton className="h-12 w-96 max-w-full" />
      </div>
      {Array.from({ length: 4 }, (_, i) => (
        <Skeleton key={i} className="h-16 w-full" />
      ))}
    </div>
  );
}
