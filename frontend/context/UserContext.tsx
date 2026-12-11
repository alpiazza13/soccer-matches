'use client';

import React, { createContext, useCallback, useContext, useState, useEffect } from 'react';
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

export function UserProvider({ children }: { children: React.ReactNode }) {
  const [token, setTokenState] = useState<string | null>(null);
  const [hideScores, setHideScoresState] = useState(false);
  const [isLoadingSettings, setIsLoadingSettings] = useState(true);

  // Declared before the effect that calls it. useCallback keeps it the same function on every
  // render, so listing it in the effect's dependencies still runs the effect once, on mount.
  const logout = useCallback(() => {
    setTokenState(null);
    localStorage.removeItem('soccer_access_token');
  }, []);

  useEffect(() => {
    const savedToken = localStorage.getItem('soccer_access_token');
    if (savedToken) {
      setTokenState(savedToken);
      api.GET('/users/me', { headers: authHeader(savedToken) })
      .then(({ data, response }) => {
        if (!response.ok) return logout();
        if (data) setHideScoresState(data.hide_scores);
      })
      .catch(() => logout())
      .finally(() => setIsLoadingSettings(false));
    } else {
      setIsLoadingSettings(false);
    }
  }, [logout]);

  const setHideScores = async (value: boolean) => {
    if (!token) return;
    setHideScoresState(value); // Optimistic update

    try {
      const { response } = await api.PUT('/users/settings', {
        headers: authHeader(token),
        body: { hide_scores: value },
      });
      // An HTTP error resolves the request, so it must be checked here, not only in catch.
      if (!response.ok) {
        setHideScoresState(!value);
        console.error(`Failed to save settings: HTTP ${response.status}`);
        if (response.status === 401) logout(); // Expired or invalid token: back to the login screen
      }
    } catch (error) {
      setHideScoresState(!value); // Network error
      console.error("Failed to save settings", error);
    }
  };

  const setToken = (newToken: string) => {
    setTokenState(newToken);
    localStorage.setItem('soccer_access_token', newToken); // Use consistent key
  };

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


