import { auth } from "@/lib/i18n/dictionaries/auth";
import { candidates } from "@/lib/i18n/dictionaries/candidates";
import { incidents } from "@/lib/i18n/dictionaries/incidents";
import { inventory } from "@/lib/i18n/dictionaries/inventory";
import { knowledge } from "@/lib/i18n/dictionaries/knowledge";
import { pages } from "@/lib/i18n/dictionaries/pages";
import { reporting } from "@/lib/i18n/dictionaries/reporting";
import { rfp } from "@/lib/i18n/dictionaries/rfp";
import { shell } from "@/lib/i18n/dictionaries/shell";
import { suppliers } from "@/lib/i18n/dictionaries/suppliers";
import { telemetry } from "@/lib/i18n/dictionaries/telemetry";
import { titles } from "@/lib/i18n/dictionaries/titles";
import type { Language } from "@/lib/i18n/language";

const namespaces = { auth, candidates, incidents, inventory, knowledge, pages, reporting, rfp, shell, suppliers, telemetry, titles };

type Namespaces = typeof namespaces;
export type Dictionary = { [K in keyof Namespaces]: Namespaces[K]["es"] };

function build(language: Language): Dictionary {
  return Object.fromEntries(
    Object.entries(namespaces).map(([name, messages]) => [name, messages[language]]),
  ) as Dictionary;
}

export const dictionaries: Record<Language, Dictionary> = { es: build("es"), en: build("en") };

/** Rutas de texto del diccionario (`"shell.nav.menu"`), solo las que son cadenas. */
type Paths<T, Prefix extends string = ""> = {
  [K in keyof T & string]: T[K] extends string ? `${Prefix}${K}` : T[K] extends object ? Paths<T[K], `${Prefix}${K}.`> : never;
}[keyof T & string];
export type MessageKey = Paths<Dictionary>;

export function getMessage(dictionary: Dictionary, key: MessageKey): string {
  let value: unknown = dictionary;
  for (const part of key.split(".")) value = (value as Record<string, unknown>)[part];
  return typeof value === "string" ? value : key;
}
