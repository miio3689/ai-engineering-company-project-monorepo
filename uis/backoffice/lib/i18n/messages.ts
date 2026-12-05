import type { Language } from "@/lib/i18n/language";

/**
 * Inglés de los textos en castellano que generan los servicios, hooks, validaciones
 * y etiquetas de `lib/` y `types/`. Esos módulos siguen devolviendo castellano (lo
 * comprueban los tests y no dependen de React); la interfaz los traduce al pintarlos
 * con `localize()`. Lo que no está aquí (detalles de la API, datos) se muestra tal cual.
 */
const unavailable = "El servicio no está disponible, inténtalo más tarde.";
const unavailableEn = "The service is unavailable, please try again later.";

const failedActions: Record<string, string> = {
  "cargar la cuenta": "load the account",
  "guardar el perfil": "save the profile",
  "crear la cuenta": "create the account",
  "iniciar sesión": "sign in",
  "restablecer la contraseña": "reset the password",
  "cambiar la contraseña": "change the password",
};

const EN: Record<string, string> = {
  // services/api-errors.ts y services/api-client.ts
  [unavailable]: unavailableEn,
  "No se pudo conectar con el servicio. Comprueba tu conexión e inténtalo de nuevo.":
    "Could not connect to the service. Check your connection and try again.",
  "El servicio devolvió una respuesta no válida. Inténtalo de nuevo.":
    "The service returned an invalid response. Please try again.",
  "No se encontró el recurso solicitado.": "The requested resource was not found.",
  "Los datos no son válidos. Revísalos e inténtalo de nuevo.": "The data is not valid. Review it and try again.",
  "Tu sesión ha caducado o no es válida. Inicia sesión de nuevo.":
    "Your session has expired or is invalid. Please sign in again.",
  "No se pudo comprobar la sesión. Permite el almacenamiento local e inténtalo de nuevo.":
    "Could not check your session. Allow local storage and try again.",

  // services/api.ts
  "La API devolvió un estado de candidatura no válido.": "The API returned an invalid application status.",
  "La API devolvió una etapa de candidatura no válida.": "The API returned an invalid application stage.",
  "Nombre no disponible": "Name not available",
  "Puesto no disponible": "Position not available",
  "El servicio devolvió una candidatura no válida.": "The service returned an invalid application.",
  "El servicio devolvió una nota no válida.": "The service returned an invalid note.",
  "El servicio devolvió una respuesta de notas no válida.": "The service returned an invalid notes response.",
  "El servicio devolvió un listado de candidaturas no válido.": "The service returned an invalid list of applications.",

  // services/auth.ts, services/account.ts y hooks de cuenta
  "Introduce un correo válido, por ejemplo nombre@empresa.com.": "Enter a valid email, for example name@company.com.",
  "Introduce una contraseña válida.": "Enter a valid password.",
  "Introduce tu nombre si incluyes teléfono o dirección.": "Enter your name if you include a phone number or address.",
  "Revisa el teléfono.": "Check the phone number.",
  "Revisa la dirección.": "Check the address.",
  "La API devolvió una respuesta no válida. Inténtalo de nuevo.": "The API returned an invalid response. Please try again.",
  "Ya existe una cuenta con este correo. Inicia sesión o usa otro.":
    "An account with this email already exists. Sign in or use another one.",
  "El correo o la contraseña no son correctos.": "The email or password is incorrect.",
  "No se pudieron validar los datos enviados. Revisa el formulario.": "The submitted data could not be validated. Review the form.",
  "No se pudo completar la solicitud. Inténtalo de nuevo.": "The request could not be completed. Please try again.",
  "El enlace no es válido, ha caducado o ya se ha utilizado.": "The link is invalid, has expired or has already been used.",
  "La contraseña actual es incorrecta.": "The current password is incorrect.",
  "La API no devolvió un token válido. Inténtalo de nuevo.": "The API did not return a valid token. Please try again.",
  "No hay un perfil asociado a esta cuenta. Contacta con la administración para que lo cree.":
    "There is no profile linked to this account. Contact the administration team to create it.",
  "No se pudieron validar los datos del perfil. Revisa el nombre, el teléfono y la dirección.":
    "The profile data could not be validated. Check the name, phone number and address.",
  "No se pudo conectar con la API. Comprueba tu conexión e inténtalo de nuevo.":
    "Could not connect to the API. Check your connection and try again.",
  "Introduce tu nombre.": "Enter your name.",
  "Tu cuenta se ha creado, pero no se pudo completar el inicio de sesión. Ve a Iniciar sesión con tus credenciales; no necesitas registrarte otra vez.":
    "Your account was created, but signing in could not be completed. Go to Sign in with your credentials; you don't need to register again.",
  "No se pudo guardar la sesión. Permite el almacenamiento local en tu navegador e inténtalo de nuevo.":
    "Could not save the session. Allow local storage in your browser and try again.",
  "Introduce tu contraseña actual.": "Enter your current password.",
  "No se pudo cambiar la contraseña. Comprueba tu conexión e inténtalo de nuevo.":
    "Could not change the password. Check your connection and try again.",
  "No se pudo completar la solicitud. Comprueba tu conexión e inténtalo de nuevo.":
    "The request could not be completed. Check your connection and try again.",
  "No se pudo restablecer la contraseña. Inténtalo de nuevo.": "Could not reset the password. Please try again.",

  // lib/auth-form-validation.ts y lib/password-validation.ts
  "Introduce tu contraseña.": "Enter your password.",
  "Introduce una contraseña nueva.": "Enter a new password.",
  "Confirma la nueva contraseña.": "Confirm the new password.",
  "Las contraseñas no coinciden.": "The passwords do not match.",

  // lib/candidate-form-validation.ts y lib/candidate-labels.ts
  "El nombre es obligatorio.": "Name is required.",
  "El email es obligatorio.": "Email is required.",
  "El email no tiene un formato valido.": "The email format is not valid.",
  "El telefono es obligatorio.": "Phone is required.",
  "El puesto es obligatorio.": "Position is required.",
  "El enlace de LinkedIn debe ser una URL valida.": "The LinkedIn link must be a valid URL.",
  "El enlace del CV debe ser una URL valida.": "The CV link must be a valid URL.",
  "Los anos de experiencia deben ser un entero mayor o igual a 0.": "Years of experience must be a whole number greater than or equal to 0.",
  "La fecha de aplicacion es obligatoria.": "The application date is required.",
  "Selecciona un estado valido.": "Select a valid status.",
  "Selecciona una etapa valida.": "Select a valid stage.",
  "Recibida": "Received",
  "En proceso": "In progress",
  "Seleccionada": "Selected",
  "Descartada": "Discarded",
  "Pendiente de revisión": "Pending review",
  "En revisión": "Under review",
  "Entrevista personal": "Personal interview",
  "Entrevista técnica": "Technical interview",
  "Oferta presentada": "Offer presented",

  // services/incidents.ts, services/incident-analysis.ts, types/incident.ts y hooks
  "Revisa los campos indicados e inténtalo de nuevo.": "Check the highlighted fields and try again.",
  "La incidencia ya no está disponible. Actualiza el listado e inténtalo de nuevo.":
    "The incident is no longer available. Refresh the list and try again.",
  "No se pudo conectar con el servicio de incidencias. Comprueba la conexión e inténtalo de nuevo.":
    "Could not connect to the incident service. Check the connection and try again.",
  "No se pudo preparar la descarga. Inténtalo de nuevo.": "The download could not be prepared. Please try again.",
  "No se pudo conectar con el servicio de análisis. Comprueba que la API está disponible e inténtalo de nuevo.":
    "Could not connect to the analysis service. Check that the API is available and try again.",
  "Ha ocurrido un error inesperado al procesar la solicitud.": "An unexpected error occurred while processing the request.",
  "No se pudo cargar el listado de incidencias. Inténtalo de nuevo.": "Could not load the incident list. Please try again.",
  "No se pudo cargar el resumen. Inténtalo de nuevo.": "Could not load the summary. Please try again.",
  "Fallo de equipamiento": "Equipment failure",
  "Problema de insumos": "Supplies issue",
  "Queja de cliente": "Customer complaint",
  "Incidencia de personal": "Staff incident",
  "Problema de instalaciones": "Facilities issue",
  "Sistema de caja (TPV)": "Point of sale (POS)",
  "Problema de domicilios": "Delivery issue",
  "Otra": "Other",
  "Abierta": "Open",
  "En progreso": "In progress",
  "Resuelta": "Resolved",
  "Cliente": "Customer",
  "Sede": "Branch",
  "Interno": "Internal",
  "Central (Medellín / Miami)": "Head office (Medellín / Miami)",
  "Valor no disponible": "Value not available",

  // services/inventory.ts, types/inventory.ts, lib/inventory-* y hooks
  "La operación fue cancelada.": "The operation was cancelled.",
  "No se pudo consultar el stock. Inténtalo de nuevo.": "Could not check the stock. Please try again.",
  "No se pudo cargar el historial de órdenes. Inténtalo de nuevo.": "Could not load the order history. Please try again.",
  "No se pudo cargar el inventario. Inténtalo de nuevo.": "Could not load the inventory. Please try again.",
  "Fecha no disponible": "Date not available",
  "Stock bajo": "Low stock",
  "Stock medio": "Medium stock",
  "Stock saludable": "Healthy stock",
  "Kilogramos": "Kilograms",
  "Litros": "Liters",
  "Unidades": "Units",
  "Carnes": "Meat",
  "Frutas y verduras": "Fruit and vegetables",
  "Salsas": "Sauces",
  "Bebidas": "Beverages",
  "Empaques": "Packaging",
  "Productos de limpieza": "Cleaning products",
  "Colombia": "Colombia",
  "Estados Unidos": "United States",
  "Consumo": "Consumption",
  "Merma": "Waste",

  // services/suppliers.ts y types/supplier.ts
  "Para Colombia, la moneda debe ser COP.": "For Colombia, the currency must be COP.",
  "Para USA, la moneda debe ser USD.": "For the USA, the currency must be USD.",
  "Revisa los datos del proveedor.": "Check the supplier details.",
  "Introduce el nombre del proveedor.": "Enter the supplier name.",
  "Selecciona Colombia o USA.": "Select Colombia or USA.",
  "Selecciona al menos una categoría válida.": "Select at least one valid category.",
  "La tarifa debe ser un número mayor que cero.": "The rate must be a number greater than zero.",
  "Selecciona COP o USD y comprueba que corresponda al país.": "Select COP or USD and check that it matches the country.",
  "El estado debe ser activo o suspendido.": "The status must be active or suspended.",
  "Revisa el correo de contacto.": "Check the contact email.",
  "Revisa las notas del proveedor.": "Check the supplier notes.",
  "Revisa los campos enviados: hay datos no válidos.": "Check the submitted fields: some data is not valid.",
  "El proveedor ya no existe. Vuelve a cargar el listado.": "The supplier no longer exists. Reload the list.",
  "Esta acción necesita tu confirmación explícita. Vuelve a intentarlo y confírmala.":
    "This action needs your explicit confirmation. Try again and confirm it.",
  "Esta acción necesita tu confirmación explícita.": "This action needs your explicit confirmation.",
  [`No se pudo guardar el proveedor. ${unavailable}`]: `Could not save the supplier. ${unavailableEn}`,
  "Carne": "Meat",
  "Verduras y hortalizas": "Vegetables",
  "Salsas y condimentos": "Sauces and seasonings",
  "Packaging": "Packaging",
  "Lácteos": "Dairy",
  "Carbón y combustible": "Charcoal and fuel",

  // services/knowledge.ts, services/agent-chat.ts y hooks
  "El asistente de conocimiento no está disponible en este momento. Inténtalo de nuevo en unos minutos.":
    "The knowledge assistant is not available right now. Try again in a few minutes.",
  "Escribe una pregunta de al menos 3 caracteres.": "Write a question of at least 3 characters.",
  "No se pudo obtener una respuesta. Inténtalo de nuevo.": "Could not get an answer. Please try again.",
  "No se pudo cargar el chat.": "Could not load the chat.",
  "No se pudo abrir la conversación.": "Could not open the conversation.",

  // services/rfp.ts y hooks/use-rfp-tickets.ts
  "El servicio de RFPs no está disponible en este momento. Inténtalo de nuevo en unos minutos.":
    "The RFP service is not available right now. Try again in a few minutes.",
  "Selecciona la RFP en PDF.": "Select the RFP as a PDF.",
  "Solo se aceptan RFPs en PDF.": "Only PDF RFPs are accepted.",
  "El fichero está vacío.": "The file is empty.",
  "El PDF supera el tamaño máximo de 15 MB.": "The PDF exceeds the 15 MB size limit.",
  "Explica en los comentarios qué hay que cambiar o por qué se rechaza.":
    "Explain in the comments what needs to change or why it is rejected.",
  "Esta sección ya no está esperando aprobación. Actualiza el ticket.":
    "This section is no longer awaiting approval. Refresh the ticket.",
  "La decisión no es válida.": "The decision is not valid.",
  "Este ticket no tiene un análisis pendiente de redactar o ya se está redactando.":
    "This ticket has no analysis waiting to be drafted, or it is already being drafted.",
  "No se pudieron cargar los tickets.": "Could not load the tickets.",
  "No se pudo cargar el ticket.": "Could not load the ticket.",
  "No se pudo subir la RFP.": "Could not upload the RFP.",
  "No se pudo iniciar la redacción.": "Could not start drafting.",
  "No se pudo registrar la decisión.": "Could not record the decision.",
  "Analizando": "Analyzing",
  "Descartado": "Discarded",
  "Análisis completo": "Analysis complete",
  "Generando borrador": "Generating draft",
  "En evaluación": "Under evaluation",
  "Necesita revisión humana": "Needs human review",
  "Esperando aprobación": "Awaiting approval",
  "Terminado": "Finished",
  "Aprobar": "Approve",
  "Solicitar cambios": "Request changes",
  "Rechazar": "Reject",
  "Pendiente": "Pending",
  "Evaluando": "Evaluating",
  "Evaluación superada": "Evaluation passed",
  "Revisión humana: borrador provisional": "Human review: provisional draft",
  "Recibido, en cola": "Received, queued",
  "Convirtiendo PDF a Markdown": "Converting PDF to Markdown",
  "Clasificando el documento": "Classifying the document",
  "Extrayendo metadatos": "Extracting metadata",
  "Repartiendo por departamento": "Distributing by department",
  "Departamentos analizando": "Departments analyzing",
  "Sintetizando para Marketing": "Synthesizing for Marketing",
  "Análisis listo; redacción en cola": "Analysis ready; drafting queued",
  "Generadores redactando las secciones": "Generators drafting the sections",
  "Evaluadores revisando las secciones": "Evaluators reviewing the sections",
  "Propuesta evaluada: lista para aprobación (Parte 3)": "Proposal evaluated: ready for approval (Part 3)",
  "Alguna sección agotó las iteraciones: revisión humana": "A section ran out of iterations: human review",
  "Esperando la aprobación de cada responsable": "Awaiting approval from each owner",
  "Arbitraje de un conflicto del BRIEFING": "Arbitrating a BRIEFING conflict",
  "Regenerando secciones con cambios solicitados": "Regenerating sections with requested changes",
  "Esperando la aprobación de la CEO": "Awaiting the CEO's approval",
  "Propuesta rechazada: no se genera documento final": "Proposal rejected: no final document is generated",
  "Documento final generado": "Final document generated",
  "Catering recurrente": "Recurring catering",
  "Concesión": "Concession",
  "Co-branding": "Co-branding",
  "Catering de evento": "Event catering",

  // Mensajes de estado que guardan los propios componentes
  "Candidatura creada correctamente.": "Application created successfully.",
  "No se pudo crear la candidatura.": "Could not create the application.",
  "Estado actualizado correctamente.": "Status updated successfully.",
  "No se pudo actualizar el estado.": "Could not update the status.",
  "Etapa actualizada correctamente.": "Stage updated successfully.",
  "No se pudo actualizar la etapa.": "Could not update the stage.",
  "La nota no puede estar vacia.": "The note cannot be empty.",
  "Nota agregada correctamente.": "Note added successfully.",
  "No se pudo agregar la nota.": "Could not add the note.",
  "Nota eliminada correctamente.": "Note deleted successfully.",
  "No se pudo eliminar la nota.": "Could not delete the note.",
  "Candidatura actualizada correctamente.": "Application updated successfully.",
  "No se pudo editar la candidatura.": "Could not edit the application.",
  "No se pudo cambiar el estado. Inténtalo de nuevo.": "Could not change the status. Please try again.",
  "Introduce el título de la incidencia.": "Enter the incident title.",
  "Describe brevemente la incidencia.": "Briefly describe the incident.",
  "Selecciona una categoría.": "Select a category.",
  "Selecciona un estado.": "Select a status.",
  "Selecciona el origen.": "Select the origin.",
  "Selecciona una sede.": "Select a branch.",
  "Revisa los campos señalados antes de guardar.": "Check the highlighted fields before saving.",
  "La incidencia se registró correctamente.": "The incident was registered successfully.",
  "No se pudo registrar la incidencia. Inténtalo de nuevo.": "Could not register the incident. Please try again.",
  "Error inesperado al cargar proveedores.": "Unexpected error while loading suppliers.",
  "No se pudo actualizar el proveedor.": "Could not update the supplier.",
  "Tarifa actualizada.": "Rate updated.",
  "Cambio cancelado: el proveedor no se ha modificado.": "Change cancelled: the supplier was not modified.",
  "Proveedor suspendido.": "Supplier suspended.",
  "Proveedor activado.": "Supplier activated.",
  "Selecciona el país del proveedor.": "Select the supplier's country.",
  "Selecciona al menos una categoría.": "Select at least one category.",
  "Selecciona una moneda válida.": "Select a valid currency.",
  "Selecciona un estado válido.": "Select a valid status.",
  "Introduce un correo de contacto válido, por ejemplo compras@empresa.com.": "Enter a valid contact email, for example purchasing@company.com.",
  "No se pudo crear el proveedor.": "Could not create the supplier.",
  "Selecciona un ingrediente de la lista.": "Select an ingredient from the list.",
  "Introduce una cantidad mayor que cero.": "Enter a quantity greater than zero.",
  "Introduce un costo unitario mayor que cero.": "Enter a unit cost greater than zero.",
  "Selecciona un local.": "Select a location.",
  "Revisa los campos señalados antes de registrar la entrada.": "Check the highlighted fields before registering the inbound order.",
  "No se pudo registrar la entrada. Inténtalo de nuevo.": "Could not register the inbound order. Please try again.",
  "Selecciona un motivo válido.": "Select a valid reason.",
  "Selecciona el motivo de la merma.": "Select the waste reason.",
  "Revisa los campos señalados antes de registrar la salida.": "Check the highlighted fields before registering the outbound order.",
  "No se pudo registrar la salida. Inténtalo de nuevo.": "Could not register the outbound order. Please try again.",
  "Introduce un stock válido (cero o mayor).": "Enter a valid stock (zero or more).",

  // hooks de reportes
  "No se pudo cargar el reporte técnico. Inténtalo de nuevo.": "Could not load the technical report. Please try again.",
  "No se pudo cargar el reporte semanal. Inténtalo de nuevo.": "Could not load the weekly report. Please try again.",
};

for (const [action, actionEn] of Object.entries(failedActions)) {
  EN[`No se pudo ${action}. ${unavailable}`] = `Could not ${actionEn}. ${unavailableEn}`;
}

/** Textos compuestos: `[patrón, traducción]`. */
const PATTERNS: [RegExp, (match: RegExpMatchArray) => string][] = [
  // components/create-supplier-form.tsx
  [/^Proveedor (.+) creado correctamente\. Si hay filtros activos, solo aparecerá si coincide con ellos\.$/,
    (match) => `Supplier ${match[1]} created successfully. If filters are active, it only appears if it matches them.`],
  // lib/business-performance.ts → locationLabel()
  [/^Local (.+)$/, (match) => `Location ${match[1]}`],
  // lib/business-performance.ts → etiqueta de grupo "Colombia, Estados Unidos · COP"
  [/^(.+) · ([A-Z]{3})$/, (match) => `${match[1].split(", ").map((part) => EN[part] ?? part).join(", ")} · ${match[2]}`],
];

export function localizeMessage(message: string, language: Language): string {
  if (language === "es" || !message) return message;
  const exact = EN[message];
  if (exact) return exact;
  for (const [pattern, translate] of PATTERNS) {
    const match = message.match(pattern);
    if (match) return translate(match);
  }
  return message;
}
