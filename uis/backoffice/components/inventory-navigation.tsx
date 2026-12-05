"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import { useLanguage } from "@/components/language-provider";

const sections: { href: string; label: "products" | "inbound" | "outbound" | "orders" }[] = [
  { href: "/inventory/products", label: "products" },
  { href: "/inventory/orders/inbound", label: "inbound" },
  { href: "/inventory/orders/outbound", label: "outbound" },
  { href: "/inventory/orders", label: "orders" },
];

export default function InventoryNavigation() {
  const pathname = usePathname();
  const { t } = useLanguage();
  const m = t.inventory.nav;

  return (
    <nav
      className="flex flex-wrap gap-2"
      aria-label={m.aria}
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