"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState, type ReactNode } from "react";

import { ACCESS_TOKEN_KEY } from "@/services/api-client";

type NavLink = { href: string; label: string };
type NavTab = { title: string; links: NavLink[] };

// Same routes and labels as before, grouped into a few top-level tabs.
const tabs: NavTab[] = [
  { title: "Candidaturas", links: [{ href: "/", label: "Candidaturas" }] },
  {
    title: "Operaciones",
    links: [
      { href: "/incidents", label: "Incidencias" },
      { href: "/incidents/list", label: "Gestor de incidencias" },
      { href: "/inventory/products", label: "Inventario" },
    ],
  },
  {
    title: "Compras",
    links: [
      { href: "/suppliers", label: "Proveedores" },
      { href: "/rfp", label: "RFPs" },
    ],
  },
  {
    title: "Análisis",
    links: [
      { href: "/reporting", label: "Reporte semanal" },
      { href: "/telemetry", label: "Telemetría" },
      { href: "/knowledge", label: "Base de conocimiento" },
    ],
  },
];

const accountLinks: NavLink[] = [
  { href: "/account/profile", label: "Mi perfil" },
  { href: "/account/change-password", label: "Cambiar contraseña" },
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
  const [error, setError] = useState<string | null>(null);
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

  if (["/login", "/register", "/forgot-password", "/reset-password"].includes(pathname)) return null;

  function logout() {
    try {
      window.localStorage.removeItem(ACCESS_TOKEN_KEY);
    } catch {
      setError("No se pudo cerrar la sesión. Permite el almacenamiento local y vuelve a intentarlo.");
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

  function toggleTab(title: string) {
    setOpenTab((current) => (current === title ? null : title));
  }

  function renderDropdown(title: string, links: NavLink[], { extra, alignRight = false, itemClass = "" }: { extra?: ReactNode; alignRight?: boolean; itemClass?: string } = {}) {
    const open = openTab === title;
    const active = links.some(({ href }) => isCurrent(href));
    const id = `backoffice-tab-${title.toLowerCase().normalize("NFD").replace(/[^a-z]/g, "")}`;
    return (
      <li key={title} className={`relative ${itemClass}`}>
        <button
          type="button"
          aria-expanded={open}
          aria-controls={id}
          onClick={() => toggleTab(title)}
          className={`${tabClass} ${active ? "bg-gray-100 lg:border-gray-800 lg:bg-transparent" : "lg:border-transparent"} hover:bg-gray-100`}
        >
          {title}
          <Chevron open={open} />
        </button>
        <ul id={id} hidden={!open} className={`${dropdownClass} ${alignRight ? "lg:left-auto lg:right-0" : ""}`}>
          {links.map(({ href, label }) => (
            <li key={href}>
              <Link href={href} aria-current={isCurrent(href) ? "page" : undefined} className={subLinkClass} onClick={closeAll}>
                {label}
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
      className="relative z-40 border-b border-gray-200 bg-white px-4 text-gray-800"
      onKeyDown={(event) => {
        if (event.key === "Escape") closeAll();
      }}
    >
      <nav ref={navRef} className="mx-auto max-w-6xl py-2 lg:py-0" aria-label="Navegación del backoffice">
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
          Menú
        </button>

        <ul
          id="backoffice-menu"
          className={`${menuOpen ? "grid" : "hidden"} max-h-[calc(100dvh-4rem)] gap-1 overflow-y-auto pt-2 lg:flex lg:max-h-none lg:items-stretch lg:gap-1 lg:overflow-visible lg:pt-0`}
        >
          {tabs.map(({ title, links }) =>
            links.length === 1 ? (
              <li key={title}>
                <Link
                  href={links[0].href}
                  aria-current={isCurrent(links[0].href) ? "page" : undefined}
                  onClick={closeAll}
                  className={`${tabClass} hover:bg-gray-100 aria-[current=page]:bg-gray-100 lg:border-transparent lg:aria-[current=page]:border-gray-800 lg:aria-[current=page]:bg-transparent`}
                >
                  {links[0].label}
                </Link>
              </li>
            ) : (
              renderDropdown(title, links)
            ),
          )}
          {renderDropdown("Mi cuenta", accountLinks, {
            alignRight: true,
            itemClass: "mt-2 border-t border-gray-200 pt-2 lg:ml-auto lg:mt-0 lg:border-0 lg:pt-0",
            extra: (
            <li className="mt-1 border-t border-gray-200 pt-1">
              <button type="button" onClick={logout} className={`flex min-h-11 w-full items-center rounded px-3 text-left hover:bg-gray-100 ${focusRing}`}>
                Cerrar sesión
              </button>
            </li>
            ),
          })}
        </ul>
      </nav>
      {error && <p role="alert" className="mx-auto mb-2 max-w-6xl rounded bg-red-50 p-3 text-red-900">{error}</p>}
    </header>
  );
}
