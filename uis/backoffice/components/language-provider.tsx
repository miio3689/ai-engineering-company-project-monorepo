"use client";

import { usePathname } from "next/navigation";
import { createContext, useContext, useEffect, useMemo, useSyncExternalStore, type ReactNode } from "react";

import { dictionaries, type Dictionary } from "@/lib/i18n";
import {
  formatLocale,
  getLanguage,
  getServerLanguage,
  setLanguage,
  subscribeLanguage,
  type Language,
} from "@/lib/i18n/language";
import { localizeMessage } from "@/lib/i18n/messages";

interface LanguageContextValue {
  language: Language;
  setLanguage: (language: Language) => void;
  /** Textos de la interfaz en el idioma activo. */
  t: Dictionary;
  /** Traduce un mensaje en castellano generado por servicios, hooks o validaciones. */
  localize: (message: string | null | undefined) => string;
  /** Locale de `Intl` para el idioma activo (en castellano, el indicado por la vista). */
  locale: (spanishLocale?: string) => string;
}

const LanguageContext = createContext<LanguageContextValue | null>(null);

// Páginas con `<title>` propio en su metadata; el resto conserva el del layout.
const ROUTE_TITLES: Partial<Record<string, keyof Dictionary["titles"]>> = {
  "/login": "login",
  "/register": "register",
  "/forgot-password": "forgotPassword",
  "/reset-password": "resetPassword",
  "/account/change-password": "changePassword",
  "/account/profile": "profile",
  "/suppliers": "suppliers",
};

function useDocumentLanguage(language: Language) {
  const pathname = usePathname();

  useEffect(() => {
    document.documentElement.lang = language;
  }, [language]);

  useEffect(() => {
    const titleKey = ROUTE_TITLES[pathname];
    if (!titleKey) return;
    const title = dictionaries[language].titles[titleKey];
    const apply = () => {
      if (document.title !== title) document.title = title;
    };
    apply();
    // Next.js puede escribir el título de la metadata después de este efecto.
    const observer = new MutationObserver(apply);
    observer.observe(document.head, { childList: true, subtree: true, characterData: true });
    return () => observer.disconnect();
  }, [language, pathname]);
}

export default function LanguageProvider({ children }: { children: ReactNode }) {
  const language = useSyncExternalStore(subscribeLanguage, getLanguage, getServerLanguage);
  useDocumentLanguage(language);

  const value = useMemo<LanguageContextValue>(
    () => ({
      language,
      setLanguage,
      t: dictionaries[language],
      localize: (message) => localizeMessage(message ?? "", language),
      locale: (spanishLocale) => formatLocale(language, spanishLocale),
    }),
    [language],
  );

  return <LanguageContext.Provider value={value}>{children}</LanguageContext.Provider>;
}

export function useLanguage(): LanguageContextValue {
  const value = useContext(LanguageContext);
  if (!value) throw new Error("useLanguage must be used inside <LanguageProvider>.");
  return value;
}
