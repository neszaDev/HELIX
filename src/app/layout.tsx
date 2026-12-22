import type { Metadata } from "next";
import { Overpass, Overpass_Mono } from "next/font/google";

import { TooltipProvider } from "@/components/ui/tooltip";

import "./globals.css";

const overpass = Overpass({ subsets: ["latin"], variable: "--font-overpass" });
const overpassMono = Overpass_Mono({ subsets: ["latin"], variable: "--font-overpass-mono" });

export const metadata: Metadata = {
  title: "HELIX AI",
  description: "Enterprise knowledge and operations agent with traceable, approval-gated tools.",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" className={`${overpass.variable} ${overpassMono.variable}`}>
      <body className="min-h-dvh antialiased">
        <TooltipProvider delayDuration={300}>{children}</TooltipProvider>
      </body>
    </html>
  );
}
