"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { useLanguage } from "@/components/language-provider";

const sections: { href: string; label: "register" | "list" | "summary" }[] = [
  { href: "/incidents/register", label: "register" },
  { href: "/incidents/list", label: "list" },
  { href: "/incidents/summary", label: "summary" },
];

export default function IncidentManagerNavigation() {
  const pathname = usePathname();
  const { t } = useLanguage();
  const m = t.incidents.manager;

  return (
    <nav
      className="flex flex-wrap gap-2"
      aria-label={m.navAria}
    >
      {sections.map(({ href, label }) => (
        <Link
          key={href}
          href={href}
          aria-current={pathname === href ? "page" : undefined}
          className={`inline-flex min-h-11 items-center rounded-lg border px-4 font-semibold underline-offset-4 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-orange-700 ${
            pathname === href
              ? "border-orange-700 bg-orange-700 text-white"
              : "border-gray-300 bg-white text-gray-800 hover:bg-orange-50"
          }`}
        >
          {m[label]}
        </Link>
      ))}
    </nav>
  );
}
