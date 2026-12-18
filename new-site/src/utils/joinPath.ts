/** Разбор pathname: /join/:token → token или null. */
export function joinTokenFromPath(pathname: string): string | null {
  const m = pathname.match(/^\/join\/([^/]+)\/?$/);
  if (!m) return null;
  try {
    return decodeURIComponent(m[1]);
  } catch {
    return m[1];
  }
}
