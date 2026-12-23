/**
 * One key per distinct request until it succeeds. Sending the same body again after a
 * timeout reuses its key, so the server can tell a retry from a second gift.
 * Held by the module, not a component: closing the dialog must not lose the key.
 */
const pending = new Map<string, string>();

const idOf = (scope: string, body: unknown) => `${scope} ${JSON.stringify(body)}`;

export const requestKeyFor = (scope: string, body: unknown): string => {
  const id = idOf(scope, body);
  const key = pending.get(id) ?? crypto.randomUUID();
  pending.set(id, key);
  return key;
};

export const requestDone = (scope: string, body: unknown): void => {
  pending.delete(idOf(scope, body));
};
