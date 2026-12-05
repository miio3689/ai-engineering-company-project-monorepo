import { defineMessages } from "@/lib/i18n/define";

/** Cabeceras de las páginas internas. */
export const pages = defineMessages({
  es: {
    eyebrowOperations: "Brasaland · Operaciones",
    loadingForm: "Cargando formulario…",
    incidentList: { title: "Gestor de incidencias", intro: "Consulta los reportes y actualiza su seguimiento." },
    incidentRegister: { title: "Registrar incidencia", intro: "Registra un reporte para que el equipo pueda darle seguimiento." },
    incidentSummary: { title: "Resumen de incidencias", intro: "Consulta los totales para priorizar y distribuir el seguimiento." },
    inventoryOrders: { title: "Historial de órdenes", intro: "Entradas y salidas registradas, solo lectura." },
    inventoryProducts: { title: "Inventario de ingredientes", intro: "Consulta existencias y registra movimientos de ingredientes." },
    inventoryInbound: { title: "Registrar orden de entrada", intro: "Registra las entregas recibidas de tus proveedores." },
    inventoryOutbound: { title: "Registrar orden de salida", intro: "Registra consumos y mermas de ingredientes en cada local." },
    knowledge: {
      title: "Base de conocimiento",
      intro: "Chat en vivo con el asistente de encargados: manuales oficiales, incidencias e inventario. Si se desvía, escríbele una corrección y lo interrumpes al momento.",
    },
    reporting: {
      eyebrow: "Brasaland · Dirección",
      title: "Reporte Semanal de Costo y Merma por Local",
      intro: "Cuánto compró y cuánto perdió por merma cada local en la semana, y con qué frecuencia se quedó sin stock o recibió alertas de precio. Se actualiza automáticamente cada lunes por la mañana.",
    },
    rfp: {
      eyebrow: "Brasaland · Marketing y Experiencia Digital",
      title: "Recepción de RFPs",
      intro: "Sube cada RFP en PDF y se abre un ticket. Un flujo de agentes comprueba que sea una RFP, extrae sus datos y reparte el análisis entre Marketing, Operaciones, Procurement y Training: al terminar sabrás qué le toca a cada departamento y a quién pedírselo.",
    },
    suppliers: {
      navAria: "Navegación principal",
      backToCandidates: "← Listado de candidaturas",
      incidentAnalysis: "Análisis de incidencias",
      current: "Proveedores",
    },
    telemetry: {
      eyebrow: "Brasaland · Ingeniería",
      title: "Telemetría técnica",
      intro: "Salud operativa del sistema: volumen de eventos, errores, tiempos de carga y fallos de inicio de sesión de los últimos 7 días. Vista técnica para el equipo de ingeniería.",
    },
  },
  en: {
    eyebrowOperations: "Brasaland · Operations",
    loadingForm: "Loading form…",
    incidentList: { title: "Incident manager", intro: "Review the reports and update their follow-up." },
    incidentRegister: { title: "Register incident", intro: "Register a report so the team can follow it up." },
    incidentSummary: { title: "Incident summary", intro: "Review the totals to prioritize and distribute the follow-up." },
    inventoryOrders: { title: "Order history", intro: "Recorded inbound and outbound orders, read only." },
    inventoryProducts: { title: "Ingredient inventory", intro: "Check stock levels and record ingredient movements." },
    inventoryInbound: { title: "Register inbound order", intro: "Record the deliveries received from your suppliers." },
    inventoryOutbound: { title: "Register outbound order", intro: "Record ingredient consumption and waste at each location." },
    knowledge: {
      title: "Knowledge base",
      intro: "Live chat with the managers' assistant: official manuals, incidents and inventory. If it goes off track, write a correction and you interrupt it right away.",
    },
    reporting: {
      eyebrow: "Brasaland · Management",
      title: "Weekly Cost and Waste Report by Location",
      intro: "How much each location bought and lost to waste during the week, and how often it ran out of stock or received price alerts. It updates automatically every Monday morning.",
    },
    rfp: {
      eyebrow: "Brasaland · Marketing and Digital Experience",
      title: "RFP intake",
      intro: "Upload each RFP as a PDF and a ticket is opened. An agent workflow checks that it is an RFP, extracts its data and splits the analysis between Marketing, Operations, Procurement and Training: when it finishes you will know what each department has to do and whom to ask.",
    },
    suppliers: {
      navAria: "Main navigation",
      backToCandidates: "← Application list",
      incidentAnalysis: "Incident analysis",
      current: "Suppliers",
    },
    telemetry: {
      eyebrow: "Brasaland · Engineering",
      title: "Technical telemetry",
      intro: "Operational health of the system: event volume, errors, load times and sign-in failures over the last 7 days. Technical view for the engineering team.",
    },
  },
});
