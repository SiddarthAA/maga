import type { Metadata } from "next";
import { Geist_Mono, Instrument_Sans, Mukta, Newsreader } from "next/font/google";
import { SidebarInset, SidebarProvider } from "@/components/ui/sidebar";
import { TooltipProvider } from "@/components/ui/tooltip";
import { ParentProvider } from "@/lib/maga";
import { AppSidebar, TopBar } from "./ui";
import { ApprovalBanner } from "./tasks";
import "./globals.css";

const newsreader = Newsreader({ variable: "--font-newsreader", subsets: ["latin"], weight: ["500", "600"], style: ["normal", "italic"] });
const instrument = Instrument_Sans({ variable: "--font-instrument", subsets: ["latin"] });
const mukta = Mukta({ variable: "--font-mukta", subsets: ["devanagari"], weight: ["400", "500", "600"] });
const mono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

export const metadata: Metadata = {
  title: "Maga for Family",
  description: "How Amma and Appa are doing today, and how Maga looks after them.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${newsreader.variable} ${instrument.variable} ${mukta.variable} ${mono.variable} antialiased`}>
      <body className="font-sans">
        <TooltipProvider>
          <ParentProvider>
            <SidebarProvider>
              <AppSidebar />
              <SidebarInset className="bg-background">
                <TopBar />
                <ApprovalBanner />
                <div className="mx-auto w-full max-w-[1120px] px-4 pb-16 pt-2 sm:px-8">{children}</div>
              </SidebarInset>
            </SidebarProvider>
          </ParentProvider>
        </TooltipProvider>
      </body>
    </html>
  );
}
