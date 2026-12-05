"use client";

import { useLanguage } from "@/components/language-provider";

// Shared footer: visual only. `mt-auto` keeps it at the bottom of short pages (the body is a flex column).
export default function BackofficeFooter() {
  const { t } = useLanguage();
  return (
    <footer className="mt-auto border-t border-gray-200 bg-white text-sm text-gray-600">
      <div className="mx-auto flex w-[92%] max-w-6xl flex-col gap-1 py-5 sm:flex-row sm:items-center sm:justify-between">
        <p>
          <span className="font-semibold text-orange-800">Brasaland</span> · {t.shell.footer.internalUse}
        </p>
        <p>© 2026 Brasaland</p>
      </div>
    </footer>
  );
}
