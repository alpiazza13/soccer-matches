'use client';

import React, { createContext, useCallback, useContext, useEffect, useState, useSyncExternalStore } from 'react';
import { api, authHeader } from '../lib/api';

interface UserContextType {
  token: string | null;
  setToken: (token: string) => void;
  logout: () => void;
  hideScores: boolean;
  setHideScores: (value: boolean) => Promise<void>;
  isLoadingSettings: boolean;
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
  // The profile settings and the token they were loaded for. Settings loaded for another token
  // (or none yet) don't count: while the current token's profile loads, isLoadingSettings is true.
  const [settings, setSettings] = useState<{ token: string; hideScores: boolean } | null>(null);
  const settingsLoaded = token !== null && settings?.token === token;
  const hideScores = settingsLoaded ? settings.hideScores : false;
  const isLoadingSettings = token !== null && !settingsLoaded;

  const logout = useCallback(() => writeToken(null), []);

  // Validate each token, the saved one or a new sign-in, through GET /users/me and load its
  // settings. An invalid token or a failed request signs out.
  useEffect(() => {
    if (!token) return;
    let current = true; // a later token (or unmount) makes this response stale
    api.GET('/users/me', { headers: authHeader(token) })
      .then(({ data, response }) => {
        if (!current) return;
        if (!response.ok || !data) return logout();
        setSettings({ token, hideScores: data.hide_scores });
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
    setSettings({ token, hideScores: value }); // Optimistic update

    try {
      const { response } = await api.PUT('/users/settings', {
        headers: authHeader(token),
        body: { hide_scores: value },
      });
      // An HTTP error resolves the request, so it must be checked here, not only in catch.
      if (!response.ok) {
        setSettings({ token, hideScores: !value });
        console.error(`Failed to save settings: HTTP ${response.status}`);
        if (response.status === 401) logout(); // Expired or invalid token: back to the login screen
      }
    } catch (error) {
      setSettings({ token, hideScores: !value }); // Network error
      console.error("Failed to save settings", error);
    }
  };

  const setToken = useCallback((newToken: string) => writeToken(newToken), []);

  return (
    <UserContext.Provider value={{ token, setToken, logout, hideScores, setHideScores, isLoadingSettings }}>
      {children}
    </UserContext.Provider>
  );
}

export function useUser() {
  const context = useContext(UserContext);
  if (context === undefined) throw new Error('useUser must be used within a UserProvider');
  return context;
}
