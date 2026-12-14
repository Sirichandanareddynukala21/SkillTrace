import axios from "axios";

export type Role = "candidate" | "evaluator" | "admin";
export type User = { id: string; name: string; email: string; role: Role; github_username: string | null };
export type Session = { access_token: string; user: User };
export type ServiceStatus = { status: "ok" | "down"; detail: string };
export type Health = Record<string, ServiceStatus>;

const SESSION_KEY = "skilltrace.session";

export function loadSession(): Session | null {
  try {
    const raw = localStorage.getItem(SESSION_KEY);
    return raw ? (JSON.parse(raw) as Session) : null;
  } catch {
    return null;
  }
}

export function saveSession(session: Session | null): void {
  if (session) localStorage.setItem(SESSION_KEY, JSON.stringify(session));
  else localStorage.removeItem(SESSION_KEY);
}

/** The sign-in page, remembering where to go back to afterwards. */
export function signInPath(from: string): string {
  return from === "/" || from.startsWith("/signin") ? "/signin" : `/signin?next=${encodeURIComponent(from)}`;
}

export const api = axios.create({ baseURL: "/api", timeout: 10_000 });

api.interceptors.request.use((config) => {
  const token = loadSession()?.access_token;
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});

api.interceptors.response.use(undefined, (error: unknown) => {
  // An expired token on any page sends the user back to sign in.
  if (axios.isAxiosError(error) && error.response?.status === 401 && loadSession()) {
    saveSession(null);
    window.location.assign(signInPath(window.location.pathname));
  }
  return Promise.reject(error);
});

/** Upload one file as the request body; its name travels in `?filename=`. */
export async function uploadFile<T>(url: string, file: File): Promise<T> {
  const config = { params: { filename: file.name }, headers: { "Content-Type": file.type || "application/octet-stream" }, timeout: 60_000 };
  return (await api.post<T>(url, file, config)).data;
}

/** Fetch a protected file with the session token and hand it to the browser as a download. */
export async function downloadFile(url: string, filename: string): Promise<void> {
  const { data } = await api.get<Blob>(url, { responseType: "blob" });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(data);
  link.download = filename;
  link.click();
  URL.revokeObjectURL(link.href);
}

/** A message the user can act on, for any failed request. */
export function errorMessage(error: unknown): string {
  if (axios.isAxiosError(error)) {
    const detail: unknown = error.response?.data?.detail;
    if (typeof detail === "string") return detail;
    if (!error.response) return "Can't reach the server. Check that the backend is running, then try again.";
  }
  return "The request failed. Try again; if it repeats, check the System health page.";
}
