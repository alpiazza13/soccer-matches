'use client';

import { useState, useEffect } from 'react';
import { RefreshCw, CheckCircle2, TriangleAlert } from 'lucide-react';
import { api, authHeader, errorDetail } from '../lib/api';

interface RefreshButtonProps {
  onSyncComplete: () => void;
  onUnauthorized: () => void;
  isFresh: boolean;           
  lastSynced: string | null;
  // How the last sync ended (GET /api/matches/sync/status). Missing on a backend older than #7.
  lastStatus?: string | null;
  token: string;
}

// How long a sync counts as fresh: the backend's get_sync_freshness() threshold_seconds
// (backend/app/services/sync_service.py). Keep the two the same. Only used for "Retry in N min";
// whether the button can be pressed comes from the backend's is_fresh.
const FRESHNESS_WINDOW_MS = 5 * 60 * 1000;

// After these, the button says when it can be pressed again rather than "Data Up to Date" (#50).
const RETRY_STATUSES = new Set(['FAILED', 'PARTIAL']);

// Only problems get a line; SUCCESS, IN_PROGRESS and an unknown status show nothing.
const STATUS_WARNINGS: Record<string, { text: string; className: string }> = {
  PARTIAL: { text: 'Last sync skipped some matches', className: 'text-amber-600' },
  FAILED: { text: 'Last sync failed', className: 'text-red-600' },
};

export default function RefreshButton({
  onSyncComplete,
  onUnauthorized,
  isFresh,
  lastSynced,
  lastStatus,
  token,
}: RefreshButtonProps) {
  const warning = lastStatus ? STATUS_WARNINGS[lastStatus] : undefined;
  const [isSyncing, setIsSyncing] = useState(false);
  const [timeAgo, setTimeAgo] = useState<string>('');
  // Minutes until the sync that just failed or skipped matches stops counting as fresh.
  const [retryMinutes, setRetryMinutes] = useState(0);

  useEffect(() => {
    const calculateTimeAgo = () => {
      if (!lastSynced) {
        setTimeAgo('Never synced');
        setRetryMinutes(0);
        return;
      }

      const lastDate = new Date(lastSynced).getTime();
      const now = new Date().getTime();
      // Rounded up, so it never promises a retry sooner than the backend allows one. At most the
      // whole window: a browser clock behind the server's, or a timestamp without a timezone
      // (a SQLite backend), would otherwise give e.g. "Retry in 305 min".
      const windowMinutes = FRESHNESS_WINDOW_MS / 60000;
      setRetryMinutes(Math.min(windowMinutes, Math.max(0, Math.ceil((lastDate + FRESHNESS_WINDOW_MS - now) / 60000))));
      const diffInSeconds = Math.floor((now - lastDate) / 1000);
      const diffInMinutes = Math.floor(diffInSeconds / 60);
      const diffInHours = Math.floor(diffInMinutes / 60);
      const diffInDays = Math.floor(diffInHours / 24);

      if (diffInSeconds < 60) {
        setTimeAgo('Just now');
      } else if (diffInMinutes < 60) {
        setTimeAgo(`${diffInMinutes} ${diffInMinutes === 1 ? 'minute' : 'minutes'} ago`);
      } else if (diffInHours < 24) {
        setTimeAgo(`${diffInHours} ${diffInHours === 1 ? 'hour' : 'hours'} ago`);
      } else if (diffInDays < 7) {
        setTimeAgo(`${diffInDays} ${diffInDays === 1 ? 'day' : 'days'} ago`);
      } else {
        // Fallback to a simple date string for very old data
        setTimeAgo(new Date(lastSynced).toLocaleDateString());
      }
    };

    calculateTimeAgo();
    const interval = setInterval(calculateTimeAgo, 15000); // Every 15 s, so "Retry in N min" keeps up
    return () => clearInterval(interval); // Cleanup on unmount
  }, [lastSynced]);

  const handleRefresh = async () => {
    if (isSyncing || isFresh) return;

    setIsSyncing(true);
    try {
      const { data, error, response } = await api.POST('/api/matches/sync', { headers: authHeader(token) });

      if (response.ok && data) {
        // "Database synced successfully", "Database synced, but some matches were skipped.",
        // "Sync started in the background." or "Data is already fresh."
        alert(data.message);
        onSyncComplete();
      } else if (response.status === 401) {
        onUnauthorized();
      } else if (response.status === 429) {
        alert("Sync in progress. Please wait.");
      } else if (response.ok) {
        // 2xx without a JSON body.
        alert("Connection error");
      } else {
        // E.g. a 500 for a failed sync (#50): its detail, or a generic message when the body isn't
        // the backend's JSON (a gateway's HTML error page). Then reload the status, so the button
        // and "Last sync failed" show what happened without waiting for the next poll.
        alert(errorDetail(error) ?? "Sync failed");
        onSyncComplete();
      }

    } catch (error) {
        console.error("Sync error:", error);
        alert("Connection error");
    } finally {
        setIsSyncing(false);
    }
  };

  // What the button shows. While the data is fresh it can't be pressed; it says "Data Up to Date"
  // only when the last sync worked (#50).
  const state = isSyncing || (isFresh && lastStatus === 'IN_PROGRESS')
    ? 'syncing'
    : isFresh && lastStatus && RETRY_STATUSES.has(lastStatus)
      ? 'wait'
      : isFresh
        ? 'fresh'
        : 'ready';

  const label = {
    syncing: 'Syncing...',
    wait: retryMinutes > 0 ? `Retry in ${retryMinutes} min` : 'Retry shortly',
    fresh: 'Data Up to Date',
    ready: 'Refresh Data',
  }[state];

  return (
      <div className="flex flex-col items-end gap-1">
        <button
          onClick={handleRefresh}
          disabled={state !== 'ready'}
          className={`flex items-center gap-2 px-4 py-2 rounded-lg font-bold text-xs uppercase tracking-wider transition-all shadow-sm
            ${state === 'syncing' || state === 'wait'
              ? 'bg-slate-100 text-slate-400 cursor-not-allowed'
              : state === 'fresh'
                ? 'bg-green-50 text-green-600 cursor-default' // Green state for fresh data
                : 'bg-blue-50 text-blue-600 hover:bg-blue-100'}`}
        >
          {state === 'syncing' ? (
            <RefreshCw size={14} className="animate-spin" />
          ) : state === 'fresh' ? (
            <CheckCircle2 size={14} />
          ) : (
            <RefreshCw size={14} />
          )}

          {label}
        </button>
        
        {lastSynced && (
          <span className="text-[10px] text-slate-400 font-medium px-1">
            Last updated: {timeAgo}
          </span>
        )}

        {warning && (
          <span role="status" className={`flex items-center gap-1 text-[10px] font-medium px-1 ${warning.className}`}>
            <TriangleAlert size={10} aria-hidden="true" />
            {warning.text}
          </span>
        )}
      </div>
    );
  }