export function matchesDateRange(
  isoDate: string | null | undefined,
  dateFrom?: string,
  dateTo?: string,
): boolean {
  if (!dateFrom && !dateTo) return true;
  if (!isoDate) return false;
  const parsed = new Date(isoDate);
  if (Number.isNaN(parsed.getTime())) return false;
  // The admin's own day, the same one formatAdminDate shows.
  const day = [parsed.getFullYear(), parsed.getMonth() + 1, parsed.getDate()]
    .map((part) => String(part).padStart(2, "0"))
    .join("-");
  if (dateFrom && day < dateFrom) return false;
  if (dateTo && day > dateTo) return false;
  return true;
}

export function formatAdminDate(
  isoDate: string | null | undefined,
  locale?: string,
): string {
  if (!isoDate) return "—";
  const parsed = new Date(isoDate);
  if (Number.isNaN(parsed.getTime())) return "—";
  return parsed.toLocaleDateString(locale === "vi" ? "vi-VN" : "en-GB");
}
