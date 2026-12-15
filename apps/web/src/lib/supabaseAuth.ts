const SUPABASE_URL =
  process.env.NEXT_PUBLIC_SUPABASE_URL?.trim().replace(/\/$/, "") || "";
const SUPABASE_ANON_KEY = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY?.trim() || "";

export interface SupabaseAuthResult {
  accessToken: string | null;
  needsEmailConfirmation: boolean;
  email: string | null;
}

export function isSupabaseAuthConfigured(): boolean {
  return Boolean(SUPABASE_URL && SUPABASE_ANON_KEY);
}

interface GoTruePayload {
  access_token?: string;
  email?: string;
  user?: { email?: string };
  error_description?: string;
  msg?: string;
  message?: string;
}

async function postGoTrue(path: string, body: Record<string, string>): Promise<GoTruePayload> {
  if (!isSupabaseAuthConfigured()) {
    throw new Error("Supabase Auth is not configured for this deployment.");
  }
  const res = await fetch(`${SUPABASE_URL}${path}`, {
    method: "POST",
    headers: {
      apikey: SUPABASE_ANON_KEY,
      "Content-Type": "application/json",
    },
    body: JSON.stringify(body),
  });

  let data: GoTruePayload = {};
  try {
    data = (await res.json()) as GoTruePayload;
  } catch {
    // Non-JSON error body
  }

  if (!res.ok) {
    throw new Error(
      data.error_description ||
        data.msg ||
        data.message ||
        `Authentication request failed (${res.status})`
    );
  }
  return data;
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

export function getSupabaseGoogleOAuthUrl(redirectTo: string): string {
  const params = new URLSearchParams({
    provider: "google",
    redirect_to: redirectTo,
  });
  return `${SUPABASE_URL}/auth/v1/authorize?${params.toString()}`;
}

export function extractAccessTokenFromHash(): string | null {
  if (typeof window === "undefined") return null;
  const rawHash = window.location.hash;
  if (!rawHash || rawHash.length <= 1) return null;
  const params = new URLSearchParams(rawHash.slice(1));
  const token = params.get("access_token");
  if (!token) return null;
  window.history.replaceState(null, "", `${window.location.pathname}${window.location.search}`);
  return token;
}
