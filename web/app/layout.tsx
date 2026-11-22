import type { Metadata } from "next";
import { Suspense } from "react";
import { Geist, Geist_Mono, Instrument_Serif, Mukta } from "next/font/google";
import { SidebarInset, SidebarProvider } from "@/components/ui/sidebar";
import { TooltipProvider } from "@/components/ui/tooltip";
import { ParentProvider } from "@/lib/maga";
import { AppSidebar, TopBar } from "./ui";
import { ApprovalBanner } from "./tasks";
import { ChatDock } from "@/components/chat-dock";
import { DemoFlow } from "@/components/demo-flow";
import "./globals.css";

const serif = Instrument_Serif({ variable: "--font-instrument-serif", subsets: ["latin"], weight: "400", style: ["normal", "italic"] });
const geist = Geist({ variable: "--font-geist", subsets: ["latin"] });
const mukta = Mukta({ variable: "--font-mukta", subsets: ["devanagari"], weight: ["400", "500", "600"] });
const mono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

export const metadata: Metadata = {
  title: "Maga for Family",
  description: "How Amma and Appa are doing today, and how Maga looks after them.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${serif.variable} ${geist.variable} ${mukta.variable} ${mono.variable} antialiased`}>
      <body className="font-sans">
        <TooltipProvider>
          <ParentProvider>
            <SidebarProvider>
              <AppSidebar />
              <SidebarInset className="bg-background transition-[padding] duration-200 min-[1200px]:pr-[var(--chat-w,0px)]">
                <Suspense><TopBar /></Suspense>
                <ApprovalBanner />
                <div className="mx-auto w-full max-w-[1120px] px-4 pb-36 pt-2 sm:px-8">{children}</div>
                <ChatDock />
                <DemoFlow />
              </SidebarInset>
            </SidebarProvider>
          </ParentProvider>
        </TooltipProvider>
      </body>
    </html>
  );
}
