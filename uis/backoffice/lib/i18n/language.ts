/**
 * Idioma del backoffice (ES/EN), compartido con la web pública: misma clave de
 * `localStorage` y castellano por defecto. Es un store sin React para que lo use
 * `useSyncExternalStore`; en el servidor y en Node siempre devuelve castellano.
 */
export type Language = "es" | "en";

export const LANGUAGE_STORAGE_KEY = "brasaland-language";
export const DEFAULT_LANGUAGE: Language = "es";

const listeners = new Set<() => void>();
let current: Language | null = null;

function isLanguage(value: unknown): value is Language {
  return value === "es" || value === "en";
}

function readStoredLanguage(): Language {
  try {
    const stored = window.localStorage.getItem(LANGUAGE_STORAGE_KEY);
    return isLanguage(stored) ? stored : DEFAULT_LANGUAGE;
  } catch {
    return DEFAULT_LANGUAGE;
  }
}

export function getLanguage(): Language {
  if (typeof window === "undefined") return DEFAULT_LANGUAGE;
  current ??= readStoredLanguage();
  return current;
}

export function getServerLanguage(): Language {
  return DEFAULT_LANGUAGE;
}

export function setLanguage(language: Language): void {
  current = language;
  try {
    window.localStorage.setItem(LANGUAGE_STORAGE_KEY, language);
  } catch {
    // Sin almacenamiento el cambio dura hasta recargar la página.
  }
  listeners.forEach((listener) => listener());
}

export function subscribeLanguage(listener: () => void): () => void {
  listeners.add(listener);
  // Otra pestaña (o la web pública) cambió el idioma.
  function onStorage(event: StorageEvent) {
    if (event.key !== LANGUAGE_STORAGE_KEY) return;
    current = readStoredLanguage();
    listener();
  }
  window.addEventListener("storage", onStorage);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", onStorage);
  };
}

/** Locale para `Intl`: en castellano se conserva el de cada vista (es-ES, es-CO). */
export function formatLocale(language: Language, spanishLocale = "es-ES"): string {
  return language === "en" ? "en-US" : spanishLocale;
}
