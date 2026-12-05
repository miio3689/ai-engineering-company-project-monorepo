import type { Metadata } from "next";
import type { ReactNode } from "react";

import AuthGuard from "@/components/auth-guard";
import BackofficeFooter from "@/components/backoffice-footer";
import BackofficeNavigation from "@/components/backoffice-navigation";
import LanguageProvider from "@/components/language-provider";
import TelemetryProvider from "@/components/telemetry-provider";

import "./globals.css";

export const metadata: Metadata = {
  title: "Talent Pipeline Tracker",
  description: "Gestion interna de candidaturas para Brasaland.",
};

interface RootLayoutProps {
  children: ReactNode;
}

export default function RootLayout({ children }: RootLayoutProps) {
  return (
    <html lang="es">
      <body className="flex min-h-dvh flex-col">
        <LanguageProvider>
          <TelemetryProvider />
          <AuthGuard>
            <BackofficeNavigation />
            {children}
            <BackofficeFooter />
          </AuthGuard>
        </LanguageProvider>
      </body>
    </html>
  );
}
