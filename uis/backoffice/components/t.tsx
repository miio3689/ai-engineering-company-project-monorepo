"use client";

import { useLanguage } from "@/components/language-provider";
import { getMessage, type MessageKey } from "@/lib/i18n";

/** Texto traducido para componentes de servidor, que no pueden usar `useLanguage`. */
export default function T({ k }: { k: MessageKey }) {
  const { t } = useLanguage();
  return getMessage(t, k);
}
