export type AuthUser = {
    username: string;
    displayName: string;
    role: "admin" | "employee";
    token: string;
};

const AUTH_KEY = "sb_auth_user";
const CHAT_SESSION_KEYS = [
    "smartbridge_active_chat_session_v1",
    "smartbridge_chat_last_activity_v1",
];

export async function login(username: string, password: string): Promise<AuthUser> {
    const res = await fetch("http://localhost:8000/api/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password }),
    });

    if (!res.ok) {
        const err = await res.json().catch(() => ({ detail: "Login failed" }));
        throw new Error(err.detail || "Invalid credentials");
    }

    const data: AuthUser = await res.json();
    localStorage.setItem(AUTH_KEY, JSON.stringify(data));
    return data;
}

export function logout(): void {
    localStorage.removeItem(AUTH_KEY);
    CHAT_SESSION_KEYS.forEach((key) => localStorage.removeItem(key));
}

export function getUser(): AuthUser | null {
    try {
        const raw = localStorage.getItem(AUTH_KEY);
        if (!raw) return null;
        return JSON.parse(raw) as AuthUser;
    } catch {
        return null;
    }
}

export function isAdmin(user: AuthUser | null): boolean {
    return user?.role === "admin";
}

export function getToken(): string | null {
    const user = getUser();
    return user?.token || null;
}
