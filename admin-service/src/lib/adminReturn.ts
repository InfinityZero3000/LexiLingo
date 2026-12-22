/** Carry an internal admin destination across a separate browser login.
 * Do not forward search parameters, fragments or arbitrary redirect URLs. */
export function adminReturnPath(role: string, path: unknown): string {
  const superAdmin = role === "super_admin";
  if (typeof path === "string" && /^\/(admin|super)(?:\/[a-zA-Z0-9_-]+)*$/.test(path)) {
    if (superAdmin || path.startsWith("/admin")) return path;
  }
  return superAdmin ? "/super" : "/admin";
}
