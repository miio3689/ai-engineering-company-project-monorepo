import type { Metadata } from "next";
import Link from "next/link";

import LocalizedNav from "@/components/localized-nav";
import SupplierDirectory from "@/components/supplier-directory";
import T from "@/components/t";

export const metadata: Metadata = {
  title: "Directorio de proveedores | Brasaland",
  description: "Consulta proveedores, tarifas y estados por país y categoría.",
};

export default function SuppliersPage() {
  return (
    <main className="mx-auto my-6 grid w-[92%] max-w-6xl gap-6 text-gray-800 sm:my-10" itemScope itemType="https://schema.org/CollectionPage">
      <LocalizedNav className="flex flex-wrap gap-4 text-sm" labelKey="pages.suppliers.navAria">
        <Link className="rounded underline focus-visible:outline-2 focus-visible:outline-offset-4" href="/">
          <T k="pages.suppliers.backToCandidates" />
        </Link>
        <Link className="rounded underline focus-visible:outline-2 focus-visible:outline-offset-4" href="/incidents">
          <T k="pages.suppliers.incidentAnalysis" />
        </Link>
        <span aria-current="page"><T k="pages.suppliers.current" /></span>
      </LocalizedNav>
      <SupplierDirectory />
    </main>
  );
}
