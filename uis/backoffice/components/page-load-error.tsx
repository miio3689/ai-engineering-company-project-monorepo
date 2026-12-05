"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import type { ReactNode } from "react";

import { useLanguage } from "@/components/language-provider";

interface PageLoadErrorProps {
  title: ReactNode;
  message: ReactNode;
  exitHref: string;
  exitLabel: ReactNode;
}

export default function PageLoadError({
  title,
  message,
  exitHref,
  exitLabel,
}: PageLoadErrorProps) {
  const router = useRouter();
  const { t } = useLanguage();

  return (
    <main className="page-shell">
      <section className="empty-state" role="alert">
        <h1>{title}</h1>
        <p>{message}</p>
        <div className="flex flex-wrap justify-center gap-3">
          <button type="button" className="primary-button" onClick={() => router.refresh()}>
            {t.shell.pageLoadError.retry}
          </button>
          <Link className="candidate-link" href={exitHref}>
            {exitLabel}
          </Link>
        </div>
      </section>
    </main>
  );
}
