import type { Metadata } from "next";
import { Kalam, Literata, Tiro_Devanagari_Hindi } from "next/font/google";
import { Nav } from "./ui";
import "./globals.css";

const kalam = Kalam({ variable: "--font-kalam", weight: ["400", "700"], subsets: ["latin", "devanagari"] });
const literata = Literata({ variable: "--font-literata", subsets: ["latin"] });
const tiro = Tiro_Devanagari_Hindi({ variable: "--font-tiro", weight: "400", subsets: ["latin", "devanagari"] });

export const metadata: Metadata = {
  title: "Maga for Family",
  description: "Letters from home: how Amma and Appa are doing, and how Maga looks after them.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${kalam.variable} ${literata.variable} ${tiro.variable} antialiased`}>
      <body>
        <div className="edge" aria-hidden />
        <header className="bar">
          <a className="mark" href="/"><b>Maga</b><span>for the family, from far away</span></a>
          <Nav />
        </header>
        {children}
      </body>
    </html>
  );
}
