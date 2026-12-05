"use client";

import { useLanguage } from "@/components/language-provider";
import type { Language } from "@/lib/i18n/language";

const LANGUAGES: Language[] = ["es", "en"];

/** Selector ES/EN con el mismo aspecto que el de la web pública. */
export default function LanguageSwitcher({ className = "" }: { className?: string }) {
  const { language, setLanguage, t } = useLanguage();

  return (
    <div
      role="group"
      aria-label={t.shell.language.groupLabel}
      className={`flex w-fit items-center gap-1 rounded-full border border-orange-700/15 bg-white/80 p-1 text-xs font-semibold uppercase tracking-[0.2em] text-gray-800 shadow-sm ${className}`}
    >
      {LANGUAGES.map((option) => {
        const active = option === language;
        return (
          <button
            key={option}
            type="button"
            lang={option}
            aria-pressed={active}
            title={t.shell.language[option]}
            onClick={() => setLanguage(option)}
            className={`rounded-full px-3 py-1.5 transition focus-visible:outline-2 focus-visible:outline-offset-2 ${active ? "bg-orange-700 text-orange-50" : "text-orange-700/70 hover:text-orange-700"}`}
          >
            {option.toUpperCase()}
          </button>
        );
      })}
    </div>
  );
}
