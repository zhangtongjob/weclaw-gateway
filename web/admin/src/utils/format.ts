export function formatTime(iso: string | null | undefined): string {
  if (!iso) return "-";
  return String(iso).replace("T", " ").slice(0, 19);
}

export async function copyToClipboard(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}
