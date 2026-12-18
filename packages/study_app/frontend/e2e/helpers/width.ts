export function parseWidth(style: string | null) {
  if (!style) {
    return null;
  }
  const match = style.match(/width:\s*([0-9.]+)%/);
  return match ? Number(match[1]) : null;
}

export function normalizeWidthsForTest(widths: number[]) {
  const positive = widths.map((value) => Math.max(8, Number(value) || 8));
  const total = positive.reduce((sum, value) => sum + value, 0) || 1;
  return positive.map((value) => (value / total) * 100);
}
