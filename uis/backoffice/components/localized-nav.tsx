"use client";

import type { ReactNode } from "react";

import { useLanguage } from "@/components/language-provider";
import { getMessage, type MessageKey } from "@/lib/i18n";

/** `<nav>` con `aria-label` traducido, para componentes de servidor. */
export default function LocalizedNav({ labelKey, className, children }: { labelKey: MessageKey; className?: string; children: ReactNode }) {
  const { t } = useLanguage();
  return (
    <nav className={className} aria-label={getMessage(t, labelKey)}>
      {children}
    </nav>
  );
}
