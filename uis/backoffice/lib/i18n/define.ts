/** Diccionario de un área de la interfaz: el inglés debe tener exactamente las mismas claves que el castellano. */
export function defineMessages<T extends object>(messages: { es: T; en: NoInfer<T> }) {
  return messages;
}
