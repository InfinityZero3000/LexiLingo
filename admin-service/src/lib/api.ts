import { authStore } from "./auth";
import { ENV } from "./env";
import { credentialsFor, sessionTransport } from "./sessionTransport";

export type ApiResponse<T> = {
  success: boolean;
  message?: string;
  data?: T;
  error?: string;
};

export class ApiError extends Error {
  status: number;
  payload?: any;

  constructor(message: string, status: number, payload?: any) {
    super(message);
    this.status = status;
    this.payload = payload;
  }
}

export class NoAdminRoleError extends Error {}

/** Whether a failed session check is the server's verdict on this session. */
export const endsSession = (error: unknown): boolean =>
  error instanceof NoAdminRoleError ||
  (error instanceof ApiError && (error.status === 401 || error.status === 403));

type ApiFetchOptions = RequestInit & {
  skipAuth?: boolean;
};

// Track refresh state to avoid concurrent refresh calls
let isRefreshing = false;
let refreshPromise: Promise<boolean> | null = null;

const TOKEN_REFRESH_BUFFER_MS = 30_000;

const getJwtExpiryMs = (token: string): number => {
  try {
    const [, payload] = token.split(".");
    if (!payload) return 0;

    const normalized = payload.replace(/-/g, "+").replace(/_/g, "/");
    const padded = normalized.padEnd(
      normalized.length + ((4 - (normalized.length % 4)) % 4),
      "="
    );
    const decoded = JSON.parse(window.atob(padded));
    return typeof decoded.exp === "number" ? decoded.exp * 1000 : 0;
  } catch {
    return 0;
  }
};

const shouldRefreshAccessToken = (token: string | null): boolean => {
  if (!token) return true;
  const expiryMs = getJwtExpiryMs(token);
  return !expiryMs || expiryMs - Date.now() <= TOKEN_REFRESH_BUFFER_MS;
};

// ─────────────────────────────────────────────────────────────────────────────
// Fallback GET/HEAD: try the primary URL first and the fallback on a network error.
// Only a TypeError falls back (connection refused / DNS / network down).
// An HTTP error (4xx, 5xx) does NOT: it is a valid answer from the server.
// ─────────────────────────────────────────────────────────────────────────────
// Pick the (base, fallback) pair for a URL.
//
// backendUrl and aiUrl default to the SAME value (DEFAULT_API_URL), so the old
// version, which checked backendUrl first, gave AI requests the backend's
// fallback. Bases without a fallback are dropped so a shared host uses the one
// it has, and the longest base wins when one is a prefix of the other.
export const resolveFallbackTarget = (
  primaryUrl: string
): { base: string; fallback: string } | null => {
  const match = ([
    { base: ENV.backendUrl, fallback: ENV.backendUrlFallback },
    { base: ENV.aiUrl, fallback: ENV.aiUrlFallback },
  ] as const)
    .filter((c) => c.base && c.fallback && primaryUrl.startsWith(c.base))
    .sort((a, b) => b.base.length - a.base.length)[0];
  return match ? { base: match.base, fallback: match.fallback } : null;
};

async function fetchWithFallback(
  primaryUrl: string,
  options: RequestInit
): Promise<Response> {
  // A lost response does not tell us whether a write (including refresh)
  // committed. Only read requests are safe to send to a second host.
  const method = (options.method ?? "GET").toUpperCase();
  if (method !== "GET" && method !== "HEAD") return fetch(primaryUrl, options);
  const target = resolveFallbackTarget(primaryUrl);

  try {
    return await fetch(primaryUrl, options);
  } catch (err) {
    // Fall back only on a network error, never on an HTTP error
    if (!(err instanceof TypeError) || !target || options.signal?.aborted) {
      throw err;
    }

    const { base: primaryBase, fallback: fallbackBase } = target;
    const path = primaryUrl.slice(primaryBase.length);
    const fallbackUrl = `${fallbackBase}${path}`;

    console.warn(
      `[API] Primary unreachable (${primaryBase}), trying fallback: ${fallbackBase}`
    );

    try {
      return await fetch(fallbackUrl, options);
    } catch {
      throw new Error(
        `[API] Could not reach the primary (${primaryBase}) ` +
        `or the fallback (${fallbackBase}). Check the network or the server status.`
      );
    }
  }
}

// ─────────────────────────────────────────────────────────────────────────────
// Refresh token
// ─────────────────────────────────────────────────────────────────────────────
const canRefresh = (): boolean => Boolean(authStore.refreshToken) || Boolean(authStore.cookieSession);

// True once the server itself refused the refresh token (401/403), as opposed to being unreachable.
let lastRefreshRejected = false;

async function tryRefreshToken(): Promise<boolean> {
  const refreshToken = authStore.refreshToken;
  const accessBefore = authStore.accessToken;
  if (!canRefresh()) return false;

  if (isRefreshing && refreshPromise) {
    return refreshPromise;
  }

  isRefreshing = true;
  refreshPromise = (async () => {
    // A token still stored from before is sent once; the server answers with the cookie.
    const transport = sessionTransport();
    try {
      const response = await fetchWithFallback(`${ENV.backendUrl}/auth/refresh`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Accept: "application/json",
          ...(ENV.apiKey ? { "X-Api-Key": ENV.apiKey } : {}),
        },
        ...credentialsFor(transport),
        body: JSON.stringify({
          ...(refreshToken ? { refresh_token: refreshToken } : {}),
          ...(transport === "cookie" ? { session: "cookie" } : {}),
        }),
      });

      if (!response.ok) {
        // Only a rejected token ends the session. A 500/503 or a rate limit
        // means the server could not answer, not that the refresh token is
        // invalid — clearing on those logged the admin out over a blip and
        // lost whatever they had open.
        lastRefreshRejected = response.status === 401 || response.status === 403;
        if (lastRefreshRejected) {
          // Tabs share localStorage. If another one rotated the token while
          // this request was in flight, the rejection is about the old one.
          const stored = authStore.refreshToken;
          if (stored && stored !== refreshToken) return true;
          const access = authStore.accessToken;
          if (access && access !== accessBefore) return true;
          authStore.clear();
        }
        return false;
      }

      lastRefreshRejected = false;
      const data = await response.json();
      authStore.accessToken = data.access_token;
      if (data.refresh_token) {
        authStore.refreshToken = data.refresh_token;
      } else if (transport === "cookie" && data.refresh_token === "") {
        authStore.refreshToken = null;
        authStore.cookieSession = true;
      }
      return true;
    } catch {
      lastRefreshRejected = false;
      // Network error: the server never answered, so the token is still as
      // valid as it was. Keep it and let the caller surface the failure.
      return false;
    } finally {
      isRefreshing = false;
      refreshPromise = null;
    }
  })();

  return refreshPromise;
}

async function getUsableAccessToken(): Promise<string | null> {
  const token = authStore.accessToken;

  if (!canRefresh()) {
    return token;
  }

  if (shouldRefreshAccessToken(token)) {
    const refreshed = await tryRefreshToken();
    if (refreshed) {
      return authStore.accessToken;
    }
  }

  return authStore.accessToken;
}

// ─────────────────────────────────────────────────────────────────────────────
// Main API fetch: takes a full URL, attaches the token, refreshes it and falls back
// ─────────────────────────────────────────────────────────────────────────────
export const apiFetch = async <T>(
  url: string,
  options: ApiFetchOptions = {}
): Promise<T> => {
  const { skipAuth = false, ...requestOptions } = options;

  const makeRequest = async (token: string | null) => {
    const headers = new Headers(requestOptions.headers);
    headers.set("Accept", "application/json");

    if (!(requestOptions.body instanceof FormData)) {
      headers.set("Content-Type", "application/json");
    }

    if (!skipAuth && token) {
      headers.set("Authorization", `Bearer ${token}`);
    }

    if (ENV.apiKey) {
      headers.set("X-Api-Key", ENV.apiKey);
    }

    return fetchWithFallback(url, { ...requestOptions, headers });
  };

  // First attempt
  let response = await makeRequest(skipAuth ? null : await getUsableAccessToken());

  // If 401 and we have a refresh token, try to refresh and retry once
  if (!skipAuth && response.status === 401 && canRefresh()) {
    const refreshed = await tryRefreshToken();
    if (refreshed) {
      response = await makeRequest(authStore.accessToken);
    } else if (!lastRefreshRejected && canRefresh()) {
      // tryRefreshToken only clears the store when the server actually
      // rejected the token. Still holding one means the refresh failed for
      // another reason (network, 503, 429): the session is not proven dead, so
      // surface the failure instead of clearing it and bouncing to /login.
      throw new ApiError("Could not renew the session right now. Please try again.", 503);
    } else {
      window.location.href = "/login";
      throw new ApiError("Session expired. Please log in again.", 401);
    }
  }

  const contentType = response.headers.get("content-type") || "";
  const payload = contentType.includes("application/json")
    ? await response.json()
    : await response.text();

  if (!response.ok) {
    if (response.status === 401 && !skipAuth) {
      authStore.clear();
      // Already on /login: a reload here re-fires the same 401 forever.
      if (window.location.pathname !== "/login") window.location.href = "/login";
    }
    
    let message = "Request failed";
    if (typeof payload === "string") {
      message = payload;
    } else if (payload && typeof payload === "object") {
      if (Array.isArray(payload.detail)) {
        message = payload.detail.map((err: any) => err.msg || JSON.stringify(err)).join(", ");
      } else if (typeof payload.detail === "string") {
        message = payload.detail;
      } else if (typeof payload.message === "string") {
        message = payload.message;
      } else if (typeof payload.error?.message === "string") {
        message = payload.error.message;
      } else if (payload.detail || payload.message) {
        message = JSON.stringify(payload.detail || payload.message);
      }
    }
    
    throw new ApiError(message, response.status, payload);
  }

  return payload as T;
};
