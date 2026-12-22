import { RunProvider } from "@/components/chat/run-context";

export default function ChatLayout({ children }: { children: React.ReactNode }) {
  return <RunProvider>{children}</RunProvider>;
}
