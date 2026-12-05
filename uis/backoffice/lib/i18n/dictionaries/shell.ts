import { defineMessages } from "@/lib/i18n/define";

/** Menú, footer, guard de sesión, páginas de error y selector de idioma. */
export const shell = defineMessages({
  es: {
    language: {
      groupLabel: "Idioma",
      es: "Cambiar a español",
      en: "Cambiar a inglés",
    },
    nav: {
      ariaLabel: "Navegación del backoffice",
      menu: "Menú",
      candidates: "Candidaturas",
      operations: "Operaciones",
      incidents: "Incidencias",
      incidentManager: "Gestor de incidencias",
      inventory: "Inventario",
      purchasing: "Compras",
      suppliers: "Proveedores",
      rfps: "RFPs",
      analytics: "Análisis",
      weeklyReport: "Reporte semanal",
      telemetry: "Telemetría",
      knowledge: "Base de conocimiento",
      account: "Mi cuenta",
      profile: "Mi perfil",
      changePassword: "Cambiar contraseña",
      logout: "Cerrar sesión",
      logoutError: "No se pudo cerrar la sesión. Permite el almacenamiento local y vuelve a intentarlo.",
    },
    footer: {
      internalUse: "Backoffice de uso interno",
    },
    guard: {
      unavailable: "No se puede comprobar la sesión. Permite el almacenamiento local en tu navegador y vuelve a intentarlo.",
      goToLogin: "Ir a iniciar sesión",
      checking: "Comprobando sesión…",
    },
    errorPage: {
      title: "No se pudo cargar esta página",
      body: "Ocurrió un problema inesperado. Inténtalo de nuevo o vuelve al inicio.",
      retry: "Reintentar",
      home: "Ir a la página principal",
      support: "Si el problema continúa, contacta con soporte.",
    },
    loading: {
      title: "Candidaturas",
      body: "Cargando informacion...",
    },
    notFound: {
      title: "Candidatura no encontrada",
      body: "No existe una candidatura con ese identificador.",
      back: "Volver al listado",
    },
    pageLoadError: {
      retry: "Reintentar",
    },
  },
  en: {
    language: {
      groupLabel: "Language",
      es: "Switch to Spanish",
      en: "Switch to English",
    },
    nav: {
      ariaLabel: "Back office navigation",
      menu: "Menu",
      candidates: "Applications",
      operations: "Operations",
      incidents: "Incidents",
      incidentManager: "Incident manager",
      inventory: "Inventory",
      purchasing: "Purchasing",
      suppliers: "Suppliers",
      rfps: "RFPs",
      analytics: "Analytics",
      weeklyReport: "Weekly report",
      telemetry: "Telemetry",
      knowledge: "Knowledge base",
      account: "My account",
      profile: "My profile",
      changePassword: "Change password",
      logout: "Log out",
      logoutError: "Could not log out. Allow local storage and try again.",
    },
    footer: {
      internalUse: "Internal back office",
    },
    guard: {
      unavailable: "Your session cannot be checked. Allow local storage in your browser and try again.",
      goToLogin: "Go to sign in",
      checking: "Checking session…",
    },
    errorPage: {
      title: "This page could not be loaded",
      body: "Something unexpected went wrong. Try again or go back to the home page.",
      retry: "Try again",
      home: "Go to the home page",
      support: "If the problem persists, contact support.",
    },
    loading: {
      title: "Applications",
      body: "Loading information...",
    },
    notFound: {
      title: "Application not found",
      body: "There is no application with that ID.",
      back: "Back to the list",
    },
    pageLoadError: {
      retry: "Try again",
    },
  },
});
