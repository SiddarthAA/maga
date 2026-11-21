"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState, type ReactNode } from "react";
import { Bell, BookHeart, House, MessagesSquare, Pill, QrCode, ScanSearch, SlidersHorizontal, Sparkles } from "lucide-react";
import {
  Sidebar, SidebarContent, SidebarGroup, SidebarGroupContent, SidebarGroupLabel, SidebarHeader,
  SidebarMenu, SidebarMenuButton, SidebarMenuItem, SidebarTrigger, useSidebar,
} from "@/components/ui/sidebar";
import { cn } from "@/lib/utils";
import { STATUS_WORDS, hindiName, useParents, type Parent, type Status } from "@/lib/maga";

const NAV = [
  ["/", "Today", House], ["/conversations", "Conversations", MessagesSquare], ["/medicines", "Medicines", Pill],
  ["/experts", "Experts", Sparkles], ["/memory", "What Maga knows", BookHeart], ["/remembers", "How Maga remembers", ScanSearch], ["/history", "Alerts and letters", Bell],
  ["/setup", "Set up a parent", QrCode], ["/settings", "Settings", SlidersHorizontal],
] as const;

export const STATUS_DOT: Record<Status, string> = { ok: "bg-good-dot", check: "bg-highlight", alert: "bg-bad" };

export function ParentAvatar({ p, className }: { p: Parent; className?: string }) {
  return (
    <span aria-hidden style={{ fontFamily: "var(--font-mukta)" }} className={cn("grid size-10 shrink-0 place-items-center rounded-full bg-secondary text-[13px] font-medium leading-none text-foreground ring-1 ring-border", className)}>
      {hindiName(p)}
    </span>
  );
}

export function AppSidebar() {
  const path = usePathname();
  const { parents, parent, setCurrent, status } = useParents();
  const { setOpenMobile } = useSidebar();
  return (
    <Sidebar>
      <SidebarHeader className="px-4 pb-2 pt-5">
        <Link href="/" className="flex items-baseline gap-2" onClick={() => setOpenMobile(false)}>
          <span className="font-display text-[25px] font-semibold leading-none">Maga</span>
          <span className="text-[13px] text-muted-foreground">for family</span>
        </Link>
      </SidebarHeader>
      <SidebarContent>
        <SidebarGroup>
          <SidebarGroupLabel className="text-[13px] font-normal text-muted-foreground">Looking after</SidebarGroupLabel>
          <SidebarGroupContent>
            <SidebarMenu className="gap-1">
              {(parents ?? []).map((p) => (
                <SidebarMenuItem key={p.id}>
                  <SidebarMenuButton size="lg" isActive={p.id === parent?.id} onClick={() => setCurrent(p.id)} className="h-auto rounded-xl py-2 data-active:bg-card data-active:ring-1 data-active:ring-border">
                    <ParentAvatar p={p} />
                    <span className="flex min-w-0 flex-col leading-tight">
                      <span className="font-medium">{p.name}</span>
                      <span className="flex items-center gap-1.5 text-[13px] text-muted-foreground">
                        <span className={cn("dot size-1.5", STATUS_DOT[status[p.id] ?? "ok"])} />
                        {status[p.id] ? STATUS_WORDS[status[p.id]] : "Checking…"}
                      </span>
                    </span>
                  </SidebarMenuButton>
                </SidebarMenuItem>
              ))}
            </SidebarMenu>
          </SidebarGroupContent>
        </SidebarGroup>
        <SidebarGroup>
          <SidebarGroupContent>
            <SidebarMenu>
              {NAV.map(([href, label, Icon]) => (
                <SidebarMenuItem key={href}>
                  <SidebarMenuButton isActive={path === href} render={<Link href={href} onClick={() => setOpenMobile(false)} />} className="rounded-lg text-[15px] data-active:font-medium">
                    <Icon className="size-4" strokeWidth={1.75} />
                    <span>{label}</span>
                  </SidebarMenuButton>
                </SidebarMenuItem>
              ))}
            </SidebarMenu>
          </SidebarGroupContent>
        </SidebarGroup>
      </SidebarContent>
    </Sidebar>
  );
}

export function TopBar() {
  const [today, setToday] = useState("");
  useEffect(() => setToday(new Date().toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata", weekday: "long", day: "numeric", month: "long" })), []);
  return (
    <header className="mx-auto flex w-full max-w-[1120px] items-center gap-3 px-4 pt-4 sm:px-8 sm:pt-6">
      <SidebarTrigger className="-ml-1 md:hidden" aria-label="Open menu" />
      <span className="ml-auto min-h-5 text-[13px] text-muted-foreground">{today && `${today}, at home`}</span>
    </header>
  );
}

export function PageTitle({ title, lede, children }: { title: string; lede?: ReactNode; children?: ReactNode }) {
  return (
    <div className="mb-8 mt-4 flex flex-wrap items-end justify-between gap-4">
      <div className="max-w-[640px]">
        <h1 className="font-display text-[31px] font-semibold leading-tight sm:text-[39px]">{title}</h1>
        {lede && <p className="mt-2 text-[15px] text-muted-foreground">{lede}</p>}
      </div>
      {children}
    </div>
  );
}

const CHIP = {
  ok: "bg-good-bg text-good", check: "bg-warn-bg text-warn", alert: "bg-bad-bg text-bad", quiet: "bg-secondary text-muted-foreground",
} as const;
export function Chip({ tone = "quiet", children, className }: { tone?: keyof typeof CHIP; children: ReactNode; className?: string }) {
  return <span className={cn("inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2.5 py-0.5 text-[13px] font-medium", CHIP[tone], className)}>{children}</span>;
}

/** A parent picker inline on pages (the sidebar has one too; on phones it's tucked away). */
export function ParentTabs() {
  const { parents, parent, setCurrent } = useParents();
  return (
    <div role="tablist" aria-label="Parent" className="inline-flex rounded-full bg-secondary p-1">
      {(parents ?? []).map((p) => (
        <button key={p.id} role="tab" aria-selected={p.id === parent?.id} onClick={() => setCurrent(p.id)}
          className={cn("min-h-9 rounded-full px-4 text-[15px] transition-colors", p.id === parent?.id ? "bg-card font-medium shadow-[0_1px_2px_rgba(31,37,71,.08)] ring-1 ring-border" : "text-muted-foreground hover:text-foreground")}>
          {p.name}
        </button>
      ))}
    </div>
  );
}
