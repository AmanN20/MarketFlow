export function initializeAuthSession(): void {
  // Each browser tab keeps its own session through refreshes.
}

export function storeAuthSession(token: string, user: unknown): void {
  sessionStorage.setItem("mf_token", token);
  sessionStorage.setItem("mf_user", JSON.stringify(user));
}

export function clearAuthSession(): void {
  sessionStorage.removeItem("mf_token");
  sessionStorage.removeItem("mf_user");
}
