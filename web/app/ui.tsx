"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Suspense, useEffect, useState, type ReactNode } from "react";
import { BookHeart, House, SlidersHorizontal, Sparkles } from "lucide-react";
import {
  Sidebar, SidebarContent, SidebarFooter, SidebarGroup, SidebarGroupContent, SidebarGroupLabel, SidebarHeader,
  SidebarMenu, SidebarMenuButton, SidebarMenuItem, SidebarTrigger, useSidebar,
} from "@/components/ui/sidebar";
import { cn } from "@/lib/utils";
import { DemoPill } from "@/components/demo-flow";
import { STATUS_WORDS, hindiName, useParents, type Parent, type Status } from "@/lib/maga";

// v3 rail: Home, then each parent, then Memory, Experts, Settings. Older pages still work by link.
const NAV = [["/memory", "Memory", BookHeart], ["/experts", "Experts", Sparkles], ["/settings", "Settings", SlidersHorizontal]] as const;
const ACTIVE = "data-active:bg-card data-active:font-medium data-active:text-foreground data-active:shadow-[var(--glow)]";

export const STATUS_DOT: Record<Status, string> = { ok: "bg-good-dot", check: "bg-highlight", alert: "bg-alert" };

export function ParentAvatar({ p, className }: { p: Parent; className?: string }) {
  return (
    <span aria-hidden style={{ fontFamily: "var(--font-mukta)" }} className={cn("grid size-10 shrink-0 place-items-center rounded-full bg-secondary text-[13px] font-medium leading-none text-foreground ring-1 ring-border", className)}>
      {hindiName(p)}
    </span>
  );
}

/** The rail's links. Reads the pathname, so it renders inside its own Suspense (see AppSidebar). */
function RailItems({ path }: { path: string }) {
  const { parents, status } = useParents();
  const { setOpenMobile } = useSidebar();
  const item = (href: string, label: ReactNode, Icon: typeof House | null, active: boolean, extra?: ReactNode) => (
    <SidebarMenuItem key={href}>
      <SidebarMenuButton isActive={active} render={<Link href={href} onClick={() => setOpenMobile(false)} />} className={cn("h-10 rounded-xl text-[15px]", ACTIVE)}>
        {Icon && <Icon className="size-4" strokeWidth={1.75} />}<span className="flex-1">{label}</span>{extra}
      </SidebarMenuButton>
    </SidebarMenuItem>
  );
  return (
    <>
      <SidebarGroup>
        <SidebarGroupContent>
          <SidebarMenu className="gap-1">
            {item("/", "Home", House, path === "/")}
            {(parents ?? []).map((p) => item(`/parent/${p.id}`, p.name, null, path === `/parent/${p.id}`,
              <span className={cn("dot size-2", STATUS_DOT[status[p.id] ?? "ok"])} aria-label={status[p.id] ? STATUS_WORDS[status[p.id]] : undefined} />))}
          </SidebarMenu>
        </SidebarGroupContent>
      </SidebarGroup>
      <SidebarGroup>
        <SidebarGroupContent>
          <SidebarMenu className="gap-1">{NAV.map(([href, label, Icon]) => item(href, label, Icon, !!path && path.startsWith(href)))}</SidebarMenu>
        </SidebarGroupContent>
      </SidebarGroup>
    </>
  );
}
function ActiveRail() { return <RailItems path={usePathname()} />; }

/** The rail itself stays outside Suspense: the sidebar switches to a sheet on phones after hydration, and doing that
 *  inside a not-yet-hydrated boundary is what caused the 390 px hydration error. Only the links wait for the pathname. */
export function AppSidebar() {
  const { setOpenMobile } = useSidebar();
  return (
    <Sidebar className="[--sidebar-width:13.75rem]">
      <SidebarHeader className="px-4 pb-3 pt-6">
        <Link href="/" className="flex items-baseline gap-2" onClick={() => setOpenMobile(false)}>
          <span className="font-display text-[30px] italic leading-none">Maga</span>
          <span className="text-[13px] text-muted-foreground">for family</span>
        </Link>
      </SidebarHeader>
      <SidebarContent className="px-1">
        <Suspense fallback={<RailItems path="" />}><ActiveRail /></Suspense>
      </SidebarContent>
      <SidebarFooter><DemoPill /></SidebarFooter>
    </Sidebar>
  );
}

/** The parent switcher: a small pill toggle with a status dot each, at the top of the content. */
export function ParentPills() {
  const { parents, parent, setCurrent, status } = useParents();
  return (
    <div role="tablist" aria-label="Parent" className="inline-flex rounded-full bg-secondary p-1">
      {(parents ?? []).map((p) => (
        <button key={p.id} role="tab" aria-selected={p.id === parent?.id} onClick={() => setCurrent(p.id)} title={status[p.id] ? STATUS_WORDS[status[p.id]] : undefined}
          className={cn("inline-flex min-h-9 items-center gap-2 rounded-full px-4 text-[15px] transition-colors", p.id === parent?.id ? "bg-card font-medium shadow-[0_1px_2px_rgba(31,37,71,.08)] ring-1 ring-border" : "text-muted-foreground hover:text-foreground")}>
          {p.name}<span className={cn("dot size-2", STATUS_DOT[status[p.id] ?? "ok"])} aria-label={status[p.id] ? STATUS_WORDS[status[p.id]] : undefined} />
        </button>
      ))}
    </div>
  );
}

export function TopBar() {
  const path = usePathname();
  const [today, setToday] = useState("");
  useEffect(() => setToday(new Date().toLocaleDateString("en-IN", { timeZone: "Asia/Kolkata", weekday: "long", day: "numeric", month: "long" })), []);
  return (
    <header className="mx-auto flex w-full max-w-[1120px] items-center gap-3 px-4 pt-4 sm:px-8 sm:pt-6">
      <SidebarTrigger className="-ml-1 md:hidden" aria-label="Open menu" />
      {path !== "/" && !path.startsWith("/parent") && <ParentPills />}
      <span className="ml-auto min-h-5 text-[13px] text-muted-foreground">{today}</span>
    </header>
  );
}

export function PageTitle({ title, lede, children }: { title: string; lede?: ReactNode; children?: ReactNode }) {
  return (
    <div className="mb-8 mt-4 flex flex-wrap items-end justify-between gap-4">
      <div className="max-w-[640px]">
        <h1 className="font-display text-[40px] italic leading-tight sm:text-[52px]">{title}</h1>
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
