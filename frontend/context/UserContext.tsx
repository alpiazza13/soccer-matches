'use client';

import React, { createContext, useCallback, useContext, useEffect, useState, useSyncExternalStore } from 'react';
import { api, authHeader } from '../lib/api';

interface UserContextType {
  token: string | null;
  setToken: (token: string) => void;
  logout: () => void;
  // Signs out only if `token` is still the current one: for a 401 on a request that started
  // before the token changed (a sign-out and sign-in, or another tab), which says nothing
  // about the new token.
  signOutIfCurrent: (token: string) => void;
  hideScores: boolean;
  // The signed-in account's email, from GET /users/me; null while signed out or loading.
  email: string | null;
  setHideScores: (value: boolean) => Promise<void>;
  isLoadingSettings: boolean;
  // The icon the signed-in user uploaded, as a PNG data URL (GET /users/me/icon); null when
  // they have none, while signed out, or while it loads. There is no default icon.
  iconUrl: string | null;
  // After an upload (the new data URL) or a reset (null): shows it without fetching it again.
  setIconUrl: (url: string | null) => void;
}

const UserContext = createContext<UserContextType | undefined>(undefined);

// The JWT lives in localStorage, which React reads as an external store (useSyncExternalStore).
// The server render has no localStorage, so it sees no token (signed out); React hydrates with that,
// then re-renders with the saved token. Reading it in useState's initializer instead would make the
// browser's first render disagree with the server's (a hydration mismatch).
const TOKEN_KEY = 'soccer_access_token';
const tokenListeners = new Set<() => void>();

function subscribeToToken(listener: () => void) {
  tokenListeners.add(listener);
  // Another tab signing in or out changes localStorage too; the browser reports it with `storage`.
  window.addEventListener('storage', listener);
  return () => {
    tokenListeners.delete(listener);
    window.removeEventListener('storage', listener);
  };
}

const readToken = () => localStorage.getItem(TOKEN_KEY);
const readTokenOnServer = () => null;

function writeToken(token: string | null) {
  if (token === null) localStorage.removeItem(TOKEN_KEY);
  else localStorage.setItem(TOKEN_KEY, token);
  tokenListeners.forEach((listener) => listener()); // `storage` only fires in the other tabs
}

export function UserProvider({ children }: { children: React.ReactNode }) {
  const token = useSyncExternalStore(subscribeToToken, readToken, readTokenOnServer);
  // The profile settings (and email) and the token they were loaded for. Settings loaded for
  // another token (or none yet) don't count: while the current token's profile loads,
  // isLoadingSettings is true and email is null.
  const [settings, setSettings] = useState<
    { token: string; hideScores: boolean; email: string | null } | null
  >(null);
  const settingsLoaded = token !== null && settings?.token === token;
  const hideScores = settingsLoaded ? settings.hideScores : false;
  const email = settingsLoaded ? settings.email : null;
  const isLoadingSettings = token !== null && !settingsLoaded;
  // The icon and the token it belongs to, like the settings: another token's icon is never shown.
  const [icon, setIcon] = useState<{ token: string; url: string | null } | null>(null);
  const iconUrl = token !== null && icon?.token === token ? icon.url : null;

  const logout = useCallback(() => writeToken(null), []);
  const signOutIfCurrent = useCallback((expired: string) => {
    if (readToken() === expired) writeToken(null);
  }, []);

  // Validate each token, the saved one or a new sign-in, through GET /users/me and load its
  // settings. An invalid token or a failed request signs out.
  useEffect(() => {
    if (!token) return;
    let current = true; // a later token (or unmount) makes this response stale
    // A failed icon request leaves the page without an icon; it doesn't sign out (the profile
    // request has just shown the token is good).
    const loadIcon = () =>
      api.GET('/users/me/icon', { headers: authHeader(token) })
        .then(({ data }) => {
          if (current && data) setIcon({ token, url: data.data_url });
        })
        .catch((error) => console.error('Failed to load the icon', error));
    api.GET('/users/me', { headers: authHeader(token) })
      .then(({ data, response }) => {
        if (!current) return;
        if (!response.ok || !data) return logout();
        setSettings({ token, hideScores: data.hide_scores, email: data.email });
        // Only asked for when there is one. A backend from before the field has no
        // has_custom_icon, which counts as no icon.
        if (data.has_custom_icon) loadIcon();
      })
      .catch(() => {
        if (current) logout();
      });
    return () => {
      current = false;
    };
  }, [token, logout]);

  const setHideScores = async (value: boolean) => {
    if (!token) return;
    // Optimistic update. It keeps this token's email, if its profile has loaded.
    setSettings((s) => ({ token, hideScores: value, email: s?.token === token ? s.email : null }));
    // Undo only while the settings still belong to this token: by the time the request fails,
    // another user's settings may have loaded.
    const revert = () => setSettings((s) => (s?.token === token ? { ...s, hideScores: !value } : s));

    try {
      const { response } = await api.PUT('/users/settings', {
        headers: authHeader(token),
        body: { hide_scores: value },
      });
      // An HTTP error resolves the request, so it must be checked here, not only in catch.
      if (!response.ok) {
        revert();
        console.error(`Failed to save settings: HTTP ${response.status}`);
        if (response.status === 401) signOutIfCurrent(token); // Expired or invalid token: back to the login screen
      }
    } catch (error) {
      revert(); // Network error
      console.error("Failed to save settings", error);
    }
  };

  const setToken = useCallback((newToken: string) => writeToken(newToken), []);
  const setIconUrl = useCallback(
    (url: string | null) => {
      if (token) setIcon({ token, url });
    },
    [token],
  );

  return (
    <UserContext.Provider value={{ token, setToken, logout, signOutIfCurrent, hideScores, email, setHideScores, isLoadingSettings, iconUrl, setIconUrl }}>
      {children}
    </UserContext.Provider>
  );
}

export function useUser() {
  const context = useContext(UserContext);
  if (context === undefined) throw new Error('useUser must be used within a UserProvider');
  return context;
}
