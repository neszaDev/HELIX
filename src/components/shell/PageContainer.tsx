import { cn } from "@/lib/utils";

/** Centered content width shared by app pages; chat owns its full-bleed workspace. */
export function PageContainer({ children, className }: { children: React.ReactNode; className?: string }) {
  return <div className={cn("mx-auto grid w-full max-w-[1440px]", className)}>{children}</div>;
}
