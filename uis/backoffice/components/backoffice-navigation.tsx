"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState, type ReactNode } from "react";

import { useLanguage } from "@/components/language-provider";
import LanguageSwitcher from "@/components/language-switcher";
import type { Dictionary } from "@/lib/i18n";
import { ACCESS_TOKEN_KEY } from "@/services/api-client";

type NavLabel = keyof Dictionary["shell"]["nav"];
type NavLink = { href: string; label: NavLabel };
// `id` is language-independent: it keeps the open tab and the dropdown ids stable when the language changes.
type NavTab = { id: string; title: NavLabel; links: NavLink[] };

// Same routes and labels as before, grouped into a few top-level tabs.
const tabs: NavTab[] = [
  { id: "candidaturas", title: "candidates", links: [{ href: "/", label: "candidates" }] },
  {
    id: "operaciones",
    title: "operations",
    links: [
      { href: "/incidents", label: "incidents" },
      { href: "/incidents/list", label: "incidentManager" },
      { href: "/inventory/products", label: "inventory" },
    ],
  },
  {
    id: "compras",
    title: "purchasing",
    links: [
      { href: "/suppliers", label: "suppliers" },
      { href: "/rfp", label: "rfps" },
    ],
  },
  {
    id: "analisis",
    title: "analytics",
    links: [
      { href: "/reporting", label: "weeklyReport" },
      { href: "/telemetry", label: "telemetry" },
      { href: "/knowledge", label: "knowledge" },
    ],
  },
];

const accountLinks: NavLink[] = [
  { href: "/account/profile", label: "profile" },
  { href: "/account/change-password", label: "changePassword" },
];

const focusRing = "focus-visible:outline-2 focus-visible:outline-offset-2";
const tabClass = `flex min-h-11 lg:min-h-14 w-full items-center justify-between gap-1 rounded px-3 font-semibold lg:w-auto lg:rounded-none lg:border-b-2 ${focusRing}`;
const subLinkClass = `flex min-h-11 items-center rounded px-3 underline hover:bg-gray-100 aria-[current=page]:bg-gray-100 aria-[current=page]:font-semibold ${focusRing}`;
const dropdownClass =
  "mt-1 grid gap-0.5 border-l border-gray-200 pl-3 lg:absolute lg:left-0 lg:top-full lg:z-50 lg:mt-1 lg:min-w-56 lg:rounded-lg lg:border lg:bg-white lg:p-1.5 lg:shadow-lg";

function Chevron({ open }: { open: boolean }) {
  return (
    <svg aria-hidden="true" viewBox="0 0 20 20" className={`h-4 w-4 transition ${open ? "rotate-180" : ""}`} fill="currentColor">
      <path d="M5.3 7.3a1 1 0 0 1 1.4 0L10 10.6l3.3-3.3a1 1 0 1 1 1.4 1.4l-4 4a1 1 0 0 1-1.4 0l-4-4a1 1 0 0 1 0-1.4z" />
    </svg>
  );
}

export default function BackofficeNavigation() {
  const pathname = usePathname();
  const { t } = useLanguage();
  const nav = t.shell.nav;
  const [error, setError] = useState<"logoutError" | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const [openTab, setOpenTab] = useState<string | null>(null);
  const navRef = useRef<HTMLElement>(null);

  useEffect(() => {
    if (!openTab) return;
    function closeOnOutsideClick(event: MouseEvent) {
      if (navRef.current && !navRef.current.contains(event.target as Node)) setOpenTab(null);
    }
    document.addEventListener("mousedown", closeOnOutsideClick);
    return () => document.removeEventListener("mousedown", closeOnOutsideClick);
  }, [openTab]);

  // Public pages have no menu: only the language switcher.
  if (["/login", "/register", "/forgot-password", "/reset-password"].includes(pathname)) {
    return (
      <header className="px-4 pt-4">
        <div className="mx-auto flex max-w-lg justify-end">
          <LanguageSwitcher />
        </div>
      </header>
    );
  }

  function logout() {
    try {
      window.localStorage.removeItem(ACCESS_TOKEN_KEY);
    } catch {
      setError("logoutError");
      return;
    }
    window.dispatchEvent(new Event("storage"));
    // Drop the authenticated document and its in-memory Next.js router cache.
    window.location.replace("/login");
  }

  const isCurrent = (href: string) =>
    pathname === href || (href === "/inventory/products" && pathname.startsWith("/inventory"));

  function closeAll() {
    setOpenTab(null);
    setMenuOpen(false);
  }

  function toggleTab(tabId: string) {
    setOpenTab((current) => (current === tabId ? null : tabId));
  }

  function renderDropdown(tabId: string, title: string, links: NavLink[], { extra, alignRight = false, itemClass = "" }: { extra?: ReactNode; alignRight?: boolean; itemClass?: string } = {}) {
    const open = openTab === tabId;
    const active = links.some(({ href }) => isCurrent(href));
    const id = `backoffice-tab-${tabId}`;
    return (
      <li key={tabId} className={`relative ${itemClass}`}>
        <button
          type="button"
          aria-expanded={open}
          aria-controls={id}
          onClick={() => toggleTab(tabId)}
          className={`${tabClass} ${active ? "bg-gray-100 lg:border-gray-800 lg:bg-transparent" : "lg:border-transparent"} hover:bg-gray-100`}
        >
          {title}
          <Chevron open={open} />
        </button>
        <ul id={id} hidden={!open} className={`${dropdownClass} ${alignRight ? "lg:left-auto lg:right-0" : ""}`}>
          {links.map(({ href, label }) => (
            <li key={href}>
              <Link href={href} aria-current={isCurrent(href) ? "page" : undefined} className={subLinkClass} onClick={closeAll}>
                {nav[label]}
              </Link>
            </li>
          ))}
          {extra}
        </ul>
      </li>
    );
  }

  return (
    <header
      className="sticky top-0 z-40 border-b border-gray-200 bg-white/95 px-4 text-gray-800 backdrop-blur-md"
      onKeyDown={(event) => {
        if (event.key === "Escape") closeAll();
      }}
    >
      <nav ref={navRef} className="mx-auto max-w-6xl py-2 lg:py-0" aria-label={nav.ariaLabel}>
        <button
          type="button"
          aria-expanded={menuOpen}
          aria-controls="backoffice-menu"
          onClick={() => setMenuOpen((open) => !open)}
          className={`inline-flex min-h-11 items-center gap-2 rounded-lg border border-gray-400 px-3 font-semibold lg:hidden ${focusRing}`}
        >
          <svg aria-hidden="true" viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
            {menuOpen ? <path d="M6 6l12 12M18 6L6 18" /> : <path d="M4 7h16M4 12h16M4 17h16" />}
          </svg>
          {nav.menu}
        </button>

        <ul
          id="backoffice-menu"
          className={`${menuOpen ? "grid" : "hidden"} max-h-[calc(100dvh-4rem)] gap-1 overflow-y-auto pt-2 lg:flex lg:max-h-none lg:items-stretch lg:gap-1 lg:overflow-visible lg:pt-0`}
        >
          {tabs.map(({ id, title, links }) =>
            links.length === 1 ? (
              <li key={id}>
                <Link
                  href={links[0].href}
                  aria-current={isCurrent(links[0].href) ? "page" : undefined}
                  onClick={closeAll}
                  className={`${tabClass} hover:bg-gray-100 aria-[current=page]:bg-gray-100 lg:border-transparent lg:aria-[current=page]:border-gray-800 lg:aria-[current=page]:bg-transparent`}
                >
                  {nav[links[0].label]}
                </Link>
              </li>
            ) : (
              renderDropdown(id, nav[title], links)
            ),
          )}
          {renderDropdown("micuenta", nav.account, accountLinks, {
            alignRight: true,
            itemClass: "mt-2 border-t border-gray-200 pt-2 lg:ml-auto lg:mt-0 lg:border-0 lg:pt-0",
            extra: (
            <li className="mt-1 border-t border-gray-200 pt-1">
              <button type="button" onClick={logout} className={`flex min-h-11 w-full items-center rounded px-3 text-left hover:bg-gray-100 ${focusRing}`}>
                {nav.logout}
              </button>
            </li>
            ),
          })}
          {/* Same item for the desktop bar and the mobile panel. */}
          <li className="mt-2 border-t border-gray-200 px-3 pt-3 pb-1 lg:mt-0 lg:flex lg:items-center lg:border-0 lg:px-0 lg:pl-2 lg:py-0">
            <LanguageSwitcher />
          </li>
        </ul>
      </nav>
      {error && <p role="alert" className="mx-auto mb-2 max-w-6xl rounded bg-red-50 p-3 text-red-900">{nav[error]}</p>}
    </header>
  );
}
