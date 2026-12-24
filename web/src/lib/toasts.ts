import { writable } from 'svelte/store';

export interface Toast {
  id: number;
  message: string;
  kind: 'info' | 'success' | 'error';
}

export const toasts = writable<Toast[]>([]);
let nextId = 1;

export function removeToast(id: number): void {
  toasts.update((items) => items.filter((item) => item.id !== id));
}

export function addToast(message: string, kind: Toast['kind'] = 'info'): number {
  const id = nextId++;
  toasts.update((items) => [...items.slice(-3), { id, message, kind }]);
  if (typeof window !== 'undefined') {
    window.setTimeout(() => removeToast(id), 4500);
  }
  return id;
}
