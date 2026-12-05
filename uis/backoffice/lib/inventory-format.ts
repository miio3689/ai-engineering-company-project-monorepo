const quantityFormatters = new Map<string, Intl.NumberFormat>();
const orderDateFormatters = new Map<string, Intl.DateTimeFormat>();

function quantityFormatter(locale: string): Intl.NumberFormat {
  let formatter = quantityFormatters.get(locale);
  if (!formatter) {
    formatter = new Intl.NumberFormat(locale, { maximumFractionDigits: 3 });
    quantityFormatters.set(locale, formatter);
  }
  return formatter;
}

function orderDateFormatter(locale: string): Intl.DateTimeFormat {
  let formatter = orderDateFormatters.get(locale);
  if (!formatter) {
    formatter = new Intl.DateTimeFormat(locale, {
      day: "numeric",
      month: "short",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
    orderDateFormatters.set(locale, formatter);
  }
  return formatter;
}

export function formatQuantity(value: number, locale = "es-ES"): string {
  return quantityFormatter(locale).format(value);
}

export function formatOrderDate(isoString: string, locale = "es-ES"): string {
  const hasTimezone = /(?:z|[+-]\d{2}:\d{2})$/i.test(isoString);
  const date = new Date(hasTimezone ? isoString : `${isoString}Z`);

  return Number.isNaN(date.getTime())
    ? "Fecha no disponible"
    : orderDateFormatter(locale).format(date);
}
