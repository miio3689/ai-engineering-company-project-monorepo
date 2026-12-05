"use client";

import { useLanguage } from "@/components/language-provider";
import InventoryNavigation from "@/components/inventory-navigation";
import InventoryProductsTable from "@/components/inventory-products-table";
import { useInventoryProducts } from "@/hooks/use-inventory-products";

export default function InventoryProductsPage() {
  const { t } = useLanguage();
  const { ingredients, loading, error, retry } = useInventoryProducts();

  return (
    <main className="mx-auto my-6 grid w-[92%] max-w-6xl min-w-0 gap-6 text-gray-800 sm:my-10">
      <header className="rounded-2xl border border-orange-200 bg-orange-50 p-5 sm:p-8">
        <p className="text-sm font-semibold text-orange-800">{t.pages.eyebrowOperations}</p>
        <h1 className="mt-2 text-2xl font-bold sm:text-3xl">{t.pages.inventoryProducts.title}</h1>
        <p className="mt-2 text-gray-700">{t.pages.inventoryProducts.intro}</p>
      </header>
      <InventoryNavigation />
      <InventoryProductsTable
        ingredients={ingredients}
        loading={loading}
        error={error}
        onRetry={retry}
      />
    </main>
  );
}