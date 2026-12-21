const SUPABASE_URL =
  process.env.NEXT_PUBLIC_SUPABASE_URL?.trim().replace(/\/$/, "") || "";
const SUPABASE_ANON_KEY = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY?.trim() || "";

export interface SupabaseAuthResult {
  accessToken: string | null;
  needsEmailConfirmation: boolean;
  email: string | null;
}

export interface SupabaseAuthHashResult {
  accessToken: string | null;
  type: string | null;
  errorDescription: string | null;
}

export function isSupabaseAuthConfigured(): boolean {
  return Boolean(SUPABASE_URL && SUPABASE_ANON_KEY);
}

interface GoTruePayload {
  access_token?: string;
  email?: string;
  user?: { email?: string };
  error_code?: string;
  error_description?: string;
  msg?: string;
  message?: string;
}

function formatGoTrueError(status: number, data: GoTruePayload): string {
  const code = (data.error_code ?? "").toLowerCase();
  const raw = data.error_description || data.msg || data.message || "";
  if (
    status === 429 ||
    code === "over_email_send_rate_limit" ||
    raw.toLowerCase().includes("rate limit")
  ) {
    return "Email confirmation is temporarily rate limited. Try again in a few minutes.";
  }
  return raw || `Authentication request failed (${status})`;
}

async function requestGoTrue(
  path: string,
  options: {
    method: "POST" | "PUT";
    body: Record<string, string>;
    bearerToken?: string;
  }
): Promise<GoTruePayload> {
  if (!isSupabaseAuthConfigured()) {
    throw new Error("Supabase Auth is not configured for this deployment.");
  }
  const headers: Record<string, string> = {
    apikey: SUPABASE_ANON_KEY,
    "Content-Type": "application/json",
  };
  if (options.bearerToken) {
    headers.Authorization = `Bearer ${options.bearerToken}`;
  }
  const res = await fetch(`${SUPABASE_URL}${path}`, {
    method: options.method,
    headers,
    body: JSON.stringify(options.body),
  });

  let data: GoTruePayload = {};
  try {
    data = (await res.json()) as GoTruePayload;
  } catch {
    // Non-JSON error body
  }

  if (!res.ok) {
    throw new Error(formatGoTrueError(res.status, data));
  }
  return data;
}

async function postGoTrue(path: string, body: Record<string, string>): Promise<GoTruePayload> {
  return requestGoTrue(path, { method: "POST", body });
}

export async function supabaseSignInWithPassword(
  email: string,
  password: string
): Promise<SupabaseAuthResult> {
  const data = await postGoTrue("/auth/v1/token?grant_type=password", {
    email: email.trim(),
    password,
  });
  return {
    accessToken: data.access_token ?? null,
    needsEmailConfirmation: false,
    email: data.user?.email ?? email.trim(),
  };
}

export async function supabaseSignUpWithPassword(
  email: string,
  password: string
): Promise<SupabaseAuthResult> {
  const data = await postGoTrue("/auth/v1/signup", {
    email: email.trim(),
    password,
  });
  const token = data.access_token ?? null;
  return {
    accessToken: token,
    needsEmailConfirmation: !token,
    email: data.user?.email ?? data.email ?? email.trim(),
  };
}

export async function supabaseResetPasswordForEmail(
  email: string,
  redirectTo: string
): Promise<void> {
  const params = new URLSearchParams({ redirect_to: redirectTo });
  await postGoTrue(`/auth/v1/recover?${params.toString()}`, {
    email: email.trim(),
  });
}

export async function supabaseUpdatePassword(
  accessToken: string,
  newPassword: string
): Promise<void> {
  await requestGoTrue("/auth/v1/user", {
    method: "PUT",
    bearerToken: accessToken,
    body: { password: newPassword },
  });
}

export function getSupabaseGoogleOAuthUrl(redirectTo: string): string {
  const params = new URLSearchParams({
    provider: "google",
    redirect_to: redirectTo,
  });
  return `${SUPABASE_URL}/auth/v1/authorize?${params.toString()}`;
}

export function extractAuthHashResult(): SupabaseAuthHashResult {
  if (typeof window === "undefined") {
    return { accessToken: null, type: null, errorDescription: null };
  }
  const url = new URL(window.location.href);
  const params = new URLSearchParams(url.hash.slice(1));
  const query = url.searchParams;
  const token = params.get("access_token");
  const type = params.get("type");
  const errorKeys = ["error", "error_description", "error_code"];
  const failed = errorKeys.some((key) => params.has(key) || query.has(key));
  if (!token && !failed) {
    return { accessToken: null, type: null, errorDescription: null };
  }
  const errorCode = params.get("error_code") || query.get("error_code");
  const callbackKeys = [
    ...errorKeys,
    "code",
    "state",
    "access_token",
    "refresh_token",
    "provider_token",
    "provider_refresh_token",
  ];
  for (const key of callbackKeys) {
    query.delete(key);
  }
  window.history.replaceState(window.history.state, "", url.pathname + url.search);
  if (failed) {
    // Provider descriptions can contain a single-use authorization code.
    const errorDescription = errorCode === "otp_expired"
      ? "This email link has expired. Request a new link to continue."
      : "Sign-in could not be completed. Use your email and password or try again later.";
    return { accessToken: null, type: null, errorDescription };
  }
  return { accessToken: token, type, errorDescription: null };
}

export function extractAccessTokenFromHash(): string | null {
  return extractAuthHashResult().accessToken;
}
