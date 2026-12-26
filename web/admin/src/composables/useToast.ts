import { reactive } from "vue";

export type ToastKind = "success" | "error" | "info";

export interface ToastEntry {
  id: number;
  message: string;
  kind: ToastKind;
}

let seq = 1;
export const toasts = reactive<ToastEntry[]>([]);

export function showToast(message: string, kind: ToastKind = "info"): void {
  const id = seq++;
  toasts.push({ id, message, kind });
  window.setTimeout(() => {
    const idx = toasts.findIndex((t) => t.id === id);
    if (idx !== -1) toasts.splice(idx, 1);
  }, 2600);
}

export function useToast() {
  return {
    toasts,
    success: (msg: string) => showToast(msg, "success"),
    error: (msg: string) => showToast(msg, "error"),
    info: (msg: string) => showToast(msg, "info"),
  };
}
