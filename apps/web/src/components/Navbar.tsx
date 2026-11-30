"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { Compass, LayoutDashboard, Menu, Plus, Settings, X } from "lucide-react";
import { AccountMenu } from "@/components/AccountMenu";
import { BrandLogo } from "@/components/BrandLogo";
import { getHealth } from "@/lib/api";

type ProviderStatus = "live" | "offline" | null;

const links = [
  { href: "/sample", label: "Explore sample", icon: Compass, match: (path: string) => path === "/sample" },
  { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard, match: (path: string) => path === "/dashboard" || (path.startsWith("/projects/") && path !== "/projects/new") },
  { href: "/settings", label: "Settings", icon: Settings, match: (path: string) => path.startsWith("/settings") },
] as const;

const statusLabel = (status: Exclude<ProviderStatus, null>) => status === "live" ? "Live research ready" : "Offline demo mode";

function NavItems({ pathname, status, close }: { pathname: string; status: ProviderStatus; close: () => void }) {
  return <>
    {links.map(({ href, label, icon: Icon, match }) => {
      const current = match(pathname);
      return <Link key={href} href={href} onClick={close} aria-current={current ? "page" : undefined}
        className="sp-nav-link inline-flex min-h-11 items-center gap-2 rounded-lg px-3 text-sm font-semibold text-slate-600 hover:bg-slate-100 hover:text-slate-900">
        <Icon className="h-4 w-4 md:hidden" aria-hidden="true" />{label}
      </Link>;
    })}
    {status && <p className={`sp-pill mx-3 my-1 self-start md:hidden ${status === "live" ? "sp-pill--ok" : "sp-pill--warn"}`}><span className="sp-dot" aria-hidden="true" />{statusLabel(status)}</p>}
    <div className="my-1 h-px bg-slate-100 md:mx-2 md:my-0 md:h-6 md:w-px md:bg-slate-200" aria-hidden="true" />
    <AccountMenu onNavigate={close} current={pathname.startsWith("/account") || pathname.startsWith("/login")} />
    <Link className="sp-button sp-button--primary mt-1 md:ml-2 md:mt-0" href="/projects/new" onClick={close} aria-current={pathname === "/projects/new" ? "page" : undefined}>
      <Plus className="h-4 w-4" aria-hidden="true" />New request
    </Link>
  </>;
}

/** usePathname is runtime data under Cache Components, so it streams inside <Suspense>. */
function ActiveNavItems(props: { status: ProviderStatus; close: () => void }) {
  const pathname = usePathname() ?? "/";
  return <NavItems pathname={pathname} {...props} />;
}

export function Navbar() {
  const headerRef = useRef<HTMLElement>(null);
  const menuRef = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const [status, setStatus] = useState<ProviderStatus>(null);

  useEffect(() => {
    const header = headerRef.current;
    if (!header) return;
    const observer = new ResizeObserver(() => document.documentElement.style.setProperty("--app-header-height", `${header.getBoundingClientRect().height}px`));
    observer.observe(header);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    let active = true;
    getHealth()
      .then(h => { if (active) setStatus(h.scrapingdog_configured ? "live" : "offline"); })
      .catch(() => { /* Status chip is informational; hide it when the API is unreachable. */ });
    return () => { active = false; };
  }, []);

  const close = () => setOpen(false);

  return <header ref={headerRef} className="sticky top-0 z-40 border-b border-slate-200/80 bg-white/90 backdrop-blur supports-[backdrop-filter]:bg-white/75">
    <div className="relative mx-auto flex h-16 max-w-7xl items-center justify-between gap-3 px-4 sm:px-6">
      <div className="flex min-w-0 items-center gap-3">
        <Link href="/" className="flex shrink-0 items-center gap-2.5 rounded-lg text-[17px] font-bold tracking-tight text-slate-900" onClick={close}>
          <BrandLogo />
        </Link>
        {status && <Link href="/settings" onClick={close} className={`sp-pill hidden lg:inline-flex ${status === "live" ? "sp-pill--ok" : "sp-pill--warn"}`} title={status === "live" ? "Scrapingdog key configured on the API" : "No Scrapingdog key · offline demo data only"}>
          <span className="sp-dot" aria-hidden="true" />{statusLabel(status)}
        </Link>}
      </div>
      <button ref={menuRef} className="sp-button sp-button--ghost md:hidden" type="button" aria-expanded={open} aria-controls="primary-navigation" aria-label={open ? "Close menu" : "Open menu"} onClick={() => setOpen(!open)}>
        {open ? <X size={20} aria-hidden="true" /> : <Menu size={20} aria-hidden="true" />}
      </button>
      <nav id="primary-navigation" aria-label="Primary navigation"
        className={`${open ? "flex" : "hidden"} absolute inset-x-0 top-full flex-col gap-1 border-b border-slate-200 bg-white p-3 shadow-lg md:static md:flex md:flex-row md:items-center md:gap-1 md:border-0 md:bg-transparent md:p-0 md:shadow-none`}
        onKeyDown={e => { if (e.key === "Escape") { close(); menuRef.current?.focus(); } }}>
        <Suspense fallback={<NavItems pathname="" status={status} close={close} />}>
          <ActiveNavItems status={status} close={close} />
        </Suspense>
      </nav>
    </div>
  </header>;
}
