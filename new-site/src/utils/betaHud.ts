/** Клиентский бета-HUD: чёрная полоса с диагностикой поверх интерфейса. */

const KEY = 'beta_hud_on';
const listeners = new Set<() => void>();

export function getBetaHudOn(): boolean {
  try {
    return localStorage.getItem(KEY) === '1';
  } catch {
    return false;
  }
}

export function setBetaHudOn(on: boolean): void {
  try {
    if (on) localStorage.setItem(KEY, '1');
    else localStorage.removeItem(KEY);
  } catch {
    // ignore
  }
  listeners.forEach((l) => l());
}

export function subscribeBetaHud(cb: () => void): () => void {
  listeners.add(cb);
  return () => listeners.delete(cb);
}
