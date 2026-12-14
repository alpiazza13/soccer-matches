'use client';

import { useEffect, useState, useCallback } from 'react';
import MatchCard from '../components/MatchCard';
import UserLogin from '../components/UserLogin';
import RefreshButton from '../components/RefreshButton';
import { Match, SyncStatus } from '../types/matches';
import { useUser } from '../context/UserContext';
import { api, authHeader, errorDetail } from '../lib/api';

export default function Home() {
  const { token, logout, signOutIfCurrent, hideScores, setHideScores } = useUser();
  const [matches, setMatches] = useState<Match[]>([]);
  const [isLoadingMore, setIsLoadingMore] = useState(false);
  const [isMatchesLoading, setIsMatchesLoading] = useState(false);
  const [syncStatus, setSyncStatus] = useState<SyncStatus | null>(null);
  const [hideDone, setHideDone] = useState(false);
  const LIMIT = 20;

  // `after` is the last match already fetched (null for the first page): the backend returns
  // only older ones. A cursor, not an offset, because ticking a match with "Hide Completed" on
  // shortens the server's filtered list, and an offset would then skip a match (#48).
  const fetchMatches = useCallback(async (after: Match | null) => {
    if (!token) return;
    setIsMatchesLoading(true);
    if (after) {
      setIsLoadingMore(true);
    }
    const cursor = after ? { before_utc_date: after.utc_date, before_match_id: after.external_id } : {};
    try {
      const { data: newData, error, response } = await api.GET('/matches', {
        params: { query: { limit: LIMIT, hide_done: hideDone, ...cursor } },
        headers: authHeader(token),
      });

      if (response.status === 401) {
        signOutIfCurrent(token);
        return;
      }

      if (!response.ok) {
        throw new Error(errorDetail(error) ?? `Request failed with status ${response.status}`);
      }

      const normalizedData = Array.isArray(newData) ? newData : [];

      setMatches(prev => {
        if (!after) return normalizedData;
        const existingIds = new Set(prev.map(m => m.external_id));
        const uniqueNewData = normalizedData.filter((m: Match) => !existingIds.has(m.external_id));
        return [...prev, ...uniqueNewData];
      });
    } catch (error) {
      console.error("Failed to fetch matches:", error);
      setMatches([]);
    } finally {
      setIsLoadingMore(false);
      setIsMatchesLoading(false);
    }
  }, [token, hideDone, signOutIfCurrent]);

  // Matches ticked since the last fetch are still in `matches` (the server filtered them out only
  // for later requests): hide them here so they disappear at once.
  const visibleMatches = hideDone ? matches.filter(match => !match.is_done) : matches;

  const toggleMatchLocal = (matchId: number, isDone: boolean) => {
      setMatches(prev => 
        prev.map(m => m.external_id === matchId ? { ...m, is_done: isDone } : m)
      );
    };

  const fetchSyncStatus = useCallback(async () => {
    try {
      const { data } = await api.GET('/api/matches/sync/status');
      if (data) {
        setSyncStatus(data);
      }
    } catch (error) {
      console.error("Failed to fetch sync status:", error);
    }
  }, []);

  const handleSyncComplete = useCallback(() => {
    fetchMatches(null);
    fetchSyncStatus();
  }, [fetchMatches, fetchSyncStatus]);


  // Also re-runs when "Hide Completed" changes: fetchMatches depends on hideDone, so this one
  // effect reloads the list for both (a second effect on [hideDone] used to fetch it twice).
  useEffect(() => {
    if (token) {
      setMatches([]); // Clear matches when user changes
      fetchMatches(null);
      fetchSyncStatus();

      const interval = setInterval(() => {fetchSyncStatus();}, 30000); // Check every 30 seconds
      return () => clearInterval(interval); // Cleanup on unmount
    }
  }, [token, fetchMatches, fetchSyncStatus]);

  useEffect(() => {
    if (!token) {
      setMatches([]);
    }
  }, [token]);

  if (!token) {
      return (
        <div className="flex flex-col items-center justify-center min-h-screen bg-slate-50">
          <div className="p-8 bg-white rounded-2xl shadow-xl border w-full max-w-md text-center">
            <h1 className="text-2xl font-bold mb-4">Welcome</h1>
            <p className="text-slate-500 mb-6 text-sm">Login or create an account to view your matches.</p>
            <UserLogin />
          </div>
        </div>
      );
    }

  // The cursor is the last match fetched. The last one shown would give the same page: a match
  // ticked since is filtered out by the server either way. The last fetched is simply the end of
  // what the server sent.
  const handleLoadMore = () => {
    fetchMatches(matches[matches.length - 1] ?? null);
  };


  const deleteAccount = async () => {
    const confirmed = window.confirm(
      "Are you sure? This will permanently delete your account and all your 'Done' match history."
    );
    
    if (!confirmed) return;

    try {
      const { error, response } = await api.DELETE('/users/me', { headers: authHeader(token) });

      if (response.status === 401) {
        signOutIfCurrent(token);
      } else if (response.ok) {
        logout();
        alert("Your account has been successfully deleted.");
      } else {
          alert(`Error: ${errorDetail(error) ?? 'Could not delete account'}`);
      }
    } catch (err) {
        console.error("Delete account failed:", err);
        alert("Server connection failed. Please try again later.");
    }
  };

  return (
      <main className="max-w-4xl mx-auto p-8 bg-slate-50 min-h-screen">

        <div className="flex justify-between items-end mb-8 border-b border-slate-200 pb-6">
          <div>
            <h1 className="text-3xl font-bold text-slate-900 tracking-tight">Matches</h1>
          </div>
          
          <div className="flex items-center gap-6">

            <div className="flex items-center gap-2 pr-4 border-r border-slate-200">
              <input
                type="checkbox"
                id="hideDone"
                checked={hideDone}
                onChange={(e) => setHideDone(e.target.checked)}
                className="w-4 h-4 rounded border-slate-300 text-blue-600 focus:ring-blue-500 cursor-pointer"
              />
              <label htmlFor="hideDone" className="text-[10px] font-bold text-slate-500 uppercase tracking-wider cursor-pointer select-none">
                Hide Completed
              </label>
            </div>

            <div className="flex items-center gap-2">
              <input
                type="checkbox"
                id="hideScores"
                checked={hideScores}
                onChange={(e) => setHideScores(e.target.checked)}
                className="w-4 h-4 rounded border-slate-300 text-blue-600 focus:ring-blue-500"
              />
              <label htmlFor="hideScores" className="text-sm font-medium text-slate-600 cursor-pointer">
                Hide Scores
              </label>
            </div>

            <RefreshButton 
              onSyncComplete={handleSyncComplete} 
              isFresh={syncStatus?.is_fresh ?? false}
              lastSynced={syncStatus?.last_run_at ?? null}
              lastStatus={syncStatus?.status ?? null}
              token={token}
              onUnauthorized={() => signOutIfCurrent(token)}
            />
            
            <button 
              onClick={deleteAccount} 
              className="text-xs font-bold text-slate-400 hover:text-red-600 uppercase tracking-wider transition-colors"
            >
              Delete Account
            </button>
            
            <button 
              onClick={logout} 
              className="text-xs font-bold text-red-500 bg-red-50 hover:bg-red-100 px-4 py-2 rounded-lg transition-all shadow-sm"
            >
              Sign Out
            </button>
          </div>
        </div>
        
        <div className="grid gap-3 mb-8">
          {isMatchesLoading && visibleMatches.length === 0 ? (
            <div className="flex items-center justify-center rounded-2xl border border-slate-200 bg-white p-10 text-slate-500">
              <div className="flex items-center gap-3">
                <span className="h-5 w-5 animate-spin rounded-full border-2 border-slate-300 border-t-blue-600" />
                <span className="text-sm font-medium">Loading matches...</span>
              </div>
            </div>
          ) : (
            visibleMatches.map((match) => (
              <MatchCard 
                key={match.external_id} 
                match={match} 
                onToggle={toggleMatchLocal}
              />
            ))
          )}
        </div>

      {visibleMatches.length > 0 && (
        <div className="flex justify-center pb-12">
          <button
            onClick={handleLoadMore}
            disabled={isLoadingMore}
            className="px-8 py-3 bg-blue-600 text-white rounded-full font-semibold shadow-lg hover:bg-blue-700 disabled:bg-slate-300 transition-all"
          >
            {isLoadingMore ? 'Loading...' : 'Load More'}
          </button>
        </div>
      )}

      </main>
    );
  }