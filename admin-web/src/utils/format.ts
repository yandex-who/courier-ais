import dayjs from "dayjs";

export function formatDateTime(value?: string | null): string {
  if (!value) return "—";
  const d = dayjs(value);
  return d.isValid() ? d.format("DD.MM.YYYY HH:mm:ss") : "—";
}

export function formatDateTimeShort(value?: string | null): string {
  if (!value) return "—";
  const d = dayjs(value);
  return d.isValid() ? d.format("DD.MM.YYYY HH:mm") : "—";
}

export function formatDateOnly(value?: string | null): string {
  if (!value) return "—";
  const d = dayjs(value);
  return d.isValid() ? d.format("DD.MM.YYYY") : "—";
}

export function formatRub(value: number): string {
  return new Intl.NumberFormat("ru-RU", {
    style: "currency",
    currency: "RUB",
    maximumFractionDigits: 2,
    minimumFractionDigits: 0,
  }).format(value);
}

export function formatMinutes(value?: number | null): string {
  if (value === null || value === undefined) return "—";
  const rounded = Math.round(value * 10) / 10;
  if (rounded < 60) return `${rounded} мин`;
  const hours = Math.floor(rounded / 60);
  const minutes = Math.round(rounded % 60);
  return `${hours} ч ${minutes} мин`;
}

export function formatAgeMinutes(ageMinutes: number): string {
  if (ageMinutes < 60) return `${ageMinutes} мин`;
  const hours = Math.floor(ageMinutes / 60);
  const minutes = ageMinutes % 60;
  return `${hours} ч ${minutes} мин`;
}

export function formatCoords(lat: number, lon: number): string {
  return `${lat.toFixed(5)}, ${lon.toFixed(5)}`;
}
