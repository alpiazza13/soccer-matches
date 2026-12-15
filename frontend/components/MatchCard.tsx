'use client';

import { Match } from '../types/matches';
import { useState } from 'react';
import { useUser } from '../context/UserContext';
import { api, authHeader } from '../lib/api';

export default function MatchCard({ match, onToggle }: { match: Match, onToggle: (id: number, isDone: boolean) => void }) {
    const { token, signOutIfCurrent, hideScores, isLoadingSettings } = useUser();
    const [done, setDone] = useState(match.is_done);
    const [showScoreLocally, setShowScoreLocally] = useState(false);

  // The API's short name can be null: fall back to the full name.
  const home = match.home_team.short_name ?? match.home_team.name;
  const away = match.away_team.short_name ?? match.away_team.name;

  const localDate = new Date(match.utc_date);
  const dateString = localDate.toLocaleDateString();
  const timeString = localDate.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit', hour12: true });

  const toggleDone = async () => {
    if (!token) return;
    const newStatus = !done;
    setDone(newStatus); // Optimistic update
    onToggle(match.external_id, newStatus); // Notify parent to update local state

    const revert = () => {
      setDone(!newStatus);
      onToggle(match.external_id, !newStatus); // Revert in parent
    };

    try {
      // The route's match_id is the Football Data API's id (external_id), not the database id.
      const { response } = await api.POST('/matches/{match_id}/status', {
        params: { path: { match_id: match.external_id }, query: { is_done: newStatus } },
        headers: authHeader(token),
      });
      // An HTTP error resolves the request, so it must be checked here, not only in catch.
      if (!response.ok) {
        revert();
        console.error(`Failed to update status: HTTP ${response.status}`);
        if (response.status === 401) signOutIfCurrent(token); // Expired or invalid token: back to the login screen
      }
    } catch (error) {
      revert(); // Network error
      console.error("Failed to update status", error);
    }
  };

  // If the global setting is toggled ON, re-hide any individually revealed scores. Done while
  // rendering, by comparing with the previous value, not in an effect: React re-renders at once
  // instead of painting the revealed score first (https://react.dev/learn/you-might-not-need-an-effect).
  const [prevHideScores, setPrevHideScores] = useState(hideScores);
  if (hideScores !== prevHideScores) {
    setPrevHideScores(hideScores);
    if (hideScores) setShowScoreLocally(false);
  }

  return (
    // On a phone (below 640px) the card is two rows, date and status first, then the teams across
    // the full width; with fixed-width side columns it was ~520px wide and the page scrolled
    // sideways onto white. From 640px it is one row, as before.
    <div className="flex flex-wrap items-center justify-between gap-y-2 p-4 bg-white border rounded-xl shadow-sm sm:flex-nowrap">
      <div className="sm:w-36">
        <div className="text-sm font-bold text-blue-700">
          {dateString} {timeString}
        </div>
        <div className="text-[10px] font-bold uppercase tracking-wider text-slate-400">
          {match.competition.name}
        </div>
      </div>

      <div className="order-last basis-full flex items-center justify-center gap-4 sm:order-none sm:basis-auto sm:flex-1">
        <span className="flex-1 text-right">{home}</span>

        <div 
          className="relative group cursor-pointer"
          onClick={() => hideScores && setShowScoreLocally(!showScoreLocally)}
        >
          <span className={`whitespace-nowrap font-mono bg-slate-100 px-2 rounded transition-all duration-300 ${
            (hideScores || isLoadingSettings) && !showScoreLocally ? 'blur-md select-none' : ''
          }`}>
            {match.score?.fullTime?.home ?? 0} - {match.score?.fullTime?.away ?? 0}
          </span>
          
          {hideScores && !showScoreLocally && (
            <span className="absolute inset-0 flex items-center justify-center text-[10px] font-bold uppercase text-slate-500 opacity-0 group-hover:opacity-100 transition-opacity">
              Show
            </span>
          )}
        </div>

        <span className="flex-1 text-left">{away}</span>
      </div>

      <div className="flex items-center justify-end gap-3 sm:w-32">
        <span className="text-xs text-slate-400 uppercase">{match.status}</span>
        <input 
          type="checkbox" 
          checked={done} 
          onChange={toggleDone}
          aria-label={`Mark ${home} vs ${away} as done`}
          className="w-5 h-5 rounded border-gray-300 text-blue-600 cursor-pointer"
        />
      </div>
    </div>
  );
}