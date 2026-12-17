const AUTH_KEYS = ["mf_token", "mf_user"] as const;

function syncFromSharedStorage(): void {
  try {
    for (const key of AUTH_KEYS) {
      const shared = localStorage.getItem(key);
      if (shared !== null) {
        sessionStorage.setItem(key, shared);
      } else {
        sessionStorage.removeItem(key);
      }
    }
  } catch {
    // Keep the current tab usable when browser storage is unavailable.
  }
}

export function initializeAuthSession(): void {
  try {
    // Preserve an existing same-tab session while promoting it for other tabs.
    for (const key of AUTH_KEYS) {
      const shared = localStorage.getItem(key);
      const currentTab = sessionStorage.getItem(key);
      if (shared === null && currentTab !== null) {
        localStorage.setItem(key, currentTab);
      }
    }
    syncFromSharedStorage();
    window.addEventListener("storage", (event) => {
      if (event.key === null || AUTH_KEYS.includes(event.key as (typeof AUTH_KEYS)[number])) {
        syncFromSharedStorage();
      }
    });
  } catch {
    // Fall back to this tab's session storage if local storage is unavailable.
  }
}

export function storeAuthSession(token: string, user: unknown): void {
  const serializedUser = JSON.stringify(user);
  try {
    localStorage.setItem("mf_token", token);
    localStorage.setItem("mf_user", serializedUser);
  } catch {
    // The current tab can still authenticate with session storage.
  }
  sessionStorage.setItem("mf_token", token);
  sessionStorage.setItem("mf_user", serializedUser);
}

export function clearAuthSession(): void {
  for (const storageName of ["localStorage", "sessionStorage"] as const) {
    try {
      const storage = window[storageName];
      storage.removeItem("mf_token");
      storage.removeItem("mf_user");
    } catch {
      // Clear whichever browser storage remains available.
    }
  }
}
