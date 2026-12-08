"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import {
  Bell, BarChart3, CalendarDays, CheckCircle2, Cpu, Factory, Film, Image as ImageIcon, KeyRound, LayoutDashboard,
  CreditCard, ListOrdered, LogOut, Menu, Moon, OctagonX, Play, Settings, Share2, Sparkles, Sun, Telescope, Tv, Users, Wallet,
} from "lucide-react";
import { api } from "@/lib/api";
import { Spinner, useToast } from "@/components/ui";
import { Me, MeCtx } from "@/components/me";


const NAV = [
  ["/", "Dashboard", LayoutDashboard], ["/channels", "Channel Management", Tv], ["/accounts", "Social Accounts", Share2],
  ["/research", "Channel Research", Telescope],
  ["/generator", "AI Content Generator", Sparkles], ["/studio", "Video Production Studio", Film],
  ["/thumbnails", "Thumbnail Generator", ImageIcon], ["/calendar", "Publishing Calendar", CalendarDays],
  ["/queue", "Publishing Queue", ListOrdered], ["/published", "Published Videos", CheckCircle2],
  ["/analytics", "Analytics", BarChart3], ["/providers", "AI Provider Settings", Cpu],
  ["/api-config", "API Configuration", KeyRound], ["/budget", "Budget Management", Wallet],
  ["/notifications", "Notifications", Bell], ["/team", "Team", Users], ["/billing", "Billing", CreditCard], ["/settings", "System Settings", Settings],
] as const;

export default function AppLayout({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const path = usePathname();
  const toast = useToast();
  const [me, setMe] = useState<Me | null>(null);
  const [unread, setUnread] = useState(0);
  const [open, setOpen] = useState(false);
  const [dark, setDark] = useState(true);
  const [busy, setBusy] = useState(false);

  const refreshMe = useCallback(() => {
    api.get<Me>("/auth/me").then(setMe).catch(() => router.replace("/login"));
    api.get("/notifications?unread=true").then((n) => setUnread(n.unread)).catch(() => {});
  }, [router]);
  useEffect(() => { refreshMe(); setDark(document.documentElement.classList.contains("dark")); }, [refreshMe]);
  useEffect(() => { setOpen(false); }, [path]);
  useEffect(() => { const t = setInterval(() => api.get("/notifications?unread=true").then((n) => setUnread(n.unread)).catch(() => {}), 30000); return () => clearInterval(t); }, []);

  function toggleTheme() {
    const next = !dark;
    setDark(next);
    document.documentElement.classList.toggle("dark", next);
    try { localStorage.setItem("theme", next ? "dark" : "light"); } catch { /* ignore */ }
  }

  async function togglePause() {
    if (!me) return;
    const pausing = !me.organization.automation_paused;
    if (pausing && !confirm("EMERGENCY STOP: stop all video production and publishing now?")) return;
    setBusy(true);
    try {
      await api.post("/automation/pause", { paused: pausing, reason: pausing ? "Emergency stop from dashboard" : "" });
      toast(pausing ? "Automation stopped" : "Automation resumed");
      refreshMe();
    } catch (e) { toast((e as Error).message, "err"); } finally { setBusy(false); }
  }

  if (!me) return <div className="flex min-h-screen items-center justify-center"><Spinner className="h-6 w-6" /></div>;
  const paused = me.organization.automation_paused;

  return (
    <MeCtx.Provider value={{ me, refreshMe }}>
      <div className="flex min-h-screen">
        <aside className={`fixed inset-y-0 left-0 z-40 w-64 transform border-r border-line bg-panel transition lg:static lg:translate-x-0 ${open ? "translate-x-0" : "-translate-x-full"}`}>
          <div className="flex h-16 items-center gap-2 border-b border-line px-4">
            <div className="rounded-lg bg-brand p-1.5 text-white"><Factory className="h-5 w-5" /></div>
            <div className="leading-tight"><div className="text-sm font-bold">AI Social Media</div><div className="text-xs text-mute">Factory</div></div>
          </div>
          <nav className="h-[calc(100vh-4rem)] space-y-0.5 overflow-y-auto p-3">
            {NAV.map(([href, label, Icon]) => {
              const active = href === "/" ? path === "/" : path.startsWith(href);
              return (
                <Link key={href} href={href} className={`flex items-center gap-3 rounded-lg px-3 py-2 text-sm ${active ? "bg-brand/15 font-semibold text-brand" : "text-mute hover:bg-panel2 hover:text-ink"}`}>
                  <Icon className="h-4 w-4" />{label}
                  {href === "/notifications" && unread > 0 && <span className="ml-auto rounded-full bg-red-500 px-1.5 text-xs text-white">{unread}</span>}
                </Link>
              );
            })}
          </nav>
        </aside>
        {open && <div className="fixed inset-0 z-30 bg-black/40 lg:hidden" onClick={() => setOpen(false)} />}
        <div className="flex min-w-0 flex-1 flex-col">
          <header className="sticky top-0 z-20 flex h-16 items-center gap-3 border-b border-line bg-panel/90 px-4 backdrop-blur">
            <button className="rounded p-2 hover:bg-panel2 lg:hidden" onClick={() => setOpen(true)} aria-label="Menu"><Menu className="h-5 w-5" /></button>
            <div className="min-w-0 flex-1 truncate text-sm text-mute">{me.organization.name} · {me.organization.timezone}</div>
            <button onClick={togglePause} disabled={busy} className={paused ? "btn bg-emerald-600 text-white hover:bg-emerald-500" : "btn-danger"} title="Emergency stop">
              {paused ? <><Play className="h-4 w-4" />Resume automation</> : <><OctagonX className="h-4 w-4" />Emergency stop</>}
            </button>
            <button className="btn-ghost px-2" onClick={toggleTheme} aria-label="Toggle theme">{dark ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}</button>
            <button className="btn-ghost px-2" title="Sign out" onClick={async () => { await api.post("/auth/logout"); router.replace("/login"); }}><LogOut className="h-4 w-4" /></button>
          </header>
          {paused && <div className="border-b border-amber-500/40 bg-amber-500/15 px-4 py-2 text-sm text-amber-700 dark:text-amber-300">Automation is paused. No videos will be produced or published until you resume.</div>}
          <main className="mx-auto w-full max-w-7xl flex-1 p-4 md:p-6">{children}</main>
        </div>
      </div>
    </MeCtx.Provider>
  );
}
