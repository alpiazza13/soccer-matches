'use client';

import Image from 'next/image';
import { useEffect, useRef, useState, useCallback } from 'react';
import MatchCard from '../components/MatchCard';
import UserLogin from '../components/UserLogin';
import RefreshButton from '../components/RefreshButton';
import Select from '../components/Select';
import AccountMenu from '../components/AccountMenu';
import { Competition, Match, MatchSort, SyncStatus } from '../types/matches';
import { useUser } from '../context/UserContext';
import { api, authHeader, errorDetail } from '../lib/api';

// The start of a local calendar day ('YYYY-MM-DD', as a date box gives it), plus `addDays`, as
// a UTC instant for date_from/date_to (#80). Local, not UTC, because the cards show local dates:
// in New York, a 20:00 kick-off on 6 Dec is 01:00Z on 7 Dec, and "To 6 Dec" must include it.
// setFullYear, because `new Date(y, …)` reads a year below 100 as 1900 + y.
function localDayStart(day: string, addDays = 0): string {
  const [year, month, date] = day.split('-').map(Number);
  const start = new Date(0);
  start.setFullYear(year, month - 1, date + addDays);
  start.setHours(0, 0, 0, 0);
  return start.toISOString();
}

// A date box's value is used only once it is a whole date from 1900 to 9998: typing a year digit
// by digit passes through 0002, 0020 and 0202, and each would otherwise send a request; and the
// day after a "To" in 9999 would be year 10000, which the backend can't read.
function usableDay(day: string): string {
  return /^\d{4}-\d{2}-\d{2}$/.test(day) && day >= '1900' && day < '9999' ? day : '';
}

export default function Home() {
  const { token, logout, signOutIfCurrent, hideScores, setHideScores, iconUrl } = useUser();
  const [matches, setMatches] = useState<Match[]>([]);
  const [isLoadingMore, setIsLoadingMore] = useState(false);
  const [isMatchesLoading, setIsMatchesLoading] = useState(false);
  // Whether the last page fetched was a full one (LIMIT matches), so there may be more. Load More
  // depends on this and on `matches`, not on `visibleMatches`: ticking every loaded match with
  // "Hide Completed" on empties the visible list, and the older matches must stay reachable (#67).
  // A total that is a multiple of LIMIT costs one extra press, which returns [] and hides it.
  const [hasMore, setHasMore] = useState(false);
  // Set when a Load More fails: the list fetched so far stays, and pressing again retries (#67).
  const [loadMoreError, setLoadMoreError] = useState<string | null>(null);
  // The search the current first page was loaded with, or null until it arrives: "No matches." is
  // shown only for an answer that was really empty, not before it comes, nor after it failed, nor
  // (naming a new search) in the render between typing it and its request going out (#74).
  const [loadedSearch, setLoadedSearch] = useState<string | null>(null);
  const [syncStatus, setSyncStatus] = useState<SyncStatus | null>(null);
  const [hideDone, setHideDone] = useState(false);
  const [sort, setSort] = useState<MatchSort>('date_desc');
  // Selected competitions' external_ids; an empty list means all competitions.
  const [competitionIds, setCompetitionIds] = useState<number[]>([]);
  const [competitionsOpen, setCompetitionsOpen] = useState(false);
  // null until GET /competitions answers, and if it fails: the filter is then not shown.
  const [competitions, setCompetitions] = useState<Competition[] | null>(null);
  // What is typed in the search box, and the search the list is loaded with: the trimmed text,
  // set SEARCH_DELAY_MS after typing stops, so a word typed sends one GET /matches (#74).
  const [searchText, setSearchText] = useState('');
  const [search, setSearch] = useState('');
  // The "From" and "To" date boxes ('YYYY-MM-DD' or ''), both days included (#80).
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const fromDay = usableDay(dateFrom);
  const toDay = usableDay(dateTo);
  // GET /matches/count for the current filters, or null while it loads and if it fails (#80).
  const [total, setTotal] = useState<number | null>(null);
  const LIMIT = 20;
  const SEARCH_DELAY_MS = 300;
  // Numbers each GET /matches; only the latest one may change the list. Changing the sort or the
  // competition while a request is out (a first page or a Load More) would otherwise let the
  // older answer land last: the wrong competition, or the other order appended to page 1.
  const latestRequest = useRef(0);
  // The same for GET /matches/count, apart: a Load More must not make the count's answer stale.
  const latestCount = useRef(0);

  // `after` is the last match already fetched (null for the first page): the backend returns
  // only the ones after it in the current order, older ones newest first (before_*) and newer
  // ones oldest first (after_*, #54). A cursor, not an offset, because ticking a match with
  // "Hide Completed" on shortens the server's filtered list, and an offset would then skip a
  // match (#48).
  const fetchMatches = useCallback(async (after: Match | null) => {
    if (!token) return;
    const request = ++latestRequest.current;
    const isLatest = () => request === latestRequest.current;
    setIsMatchesLoading(true);
    setLoadMoreError(null);
    if (after) {
      setIsLoadingMore(true);
    } else {
      setLoadedSearch(null);
    }
    const cursor = !after
      ? {}
      : sort === 'date_asc'
        ? { after_utc_date: after.utc_date, after_match_id: after.external_id }
        : { before_utc_date: after.utc_date, before_match_id: after.external_id };
    // The filters GET /matches and GET /matches/count share, besides hide_done.
    const filters = {
      ...(competitionIds.length === 0 ? {} : { competition_id: competitionIds }),
      ...(search === '' ? {} : { search }),
      ...(fromDay === '' ? {} : { date_from: localDayStart(fromDay) }),
      // The start of the day after "To", so the whole "To" day is in (date_to is excluded).
      ...(toDay === '' ? {} : { date_to: localDayStart(toDay, 1) }),
    };
    if (!after) {
      // The total, alongside the first page. Any failure (a 401 included: the list handles that,
      // or a backend from before #80 answering 404) just leaves the line out.
      const countRequest = ++latestCount.current;
      setTotal(null);
      api.GET('/matches/count', { params: { query: { hide_done: hideDone, ...filters } }, headers: authHeader(token) })
        .then(({ data, response }) => {
          if (countRequest === latestCount.current) setTotal(response.ok && data ? data.count : null);
        })
        .catch((error) => {
          console.error("Failed to count matches:", error);
          if (countRequest === latestCount.current) setTotal(null);
        });
    }
    try {
      const { data: newData, error, response } = await api.GET('/matches', {
        params: {
          // hide_done and sort first, in the order they were always sent.
          query: { limit: LIMIT, hide_done: hideDone, sort, ...filters, ...cursor },
        },
        headers: authHeader(token),
      });

      if (response.status === 401) {
        signOutIfCurrent(token);
        return;
      }

      if (!response.ok) {
        throw new Error(errorDetail(error) ?? `Request failed with status ${response.status}`);
      }

      if (!isLatest()) return;
      const normalizedData = Array.isArray(newData) ? newData : [];
      // Counted before de-duplication: a full page from the server means there may be more.
      setHasMore(normalizedData.length === LIMIT);
      if (!after) setLoadedSearch(search);

      setMatches(prev => {
        if (!after) return normalizedData;
        const existingIds = new Set(prev.map(m => m.external_id));
        const uniqueNewData = normalizedData.filter((m: Match) => !existingIds.has(m.external_id));
        return [...prev, ...uniqueNewData];
      });
    } catch (error) {
      console.error("Failed to fetch matches:", error);
      if (!isLatest()) return;
      if (after) {
        // A failed Load More keeps what is shown; only a failed first page clears the list.
        setLoadMoreError("Couldn't load more matches. Try again.");
      } else {
        setMatches([]);
        setHasMore(false);
      }
    } finally {
      if (isLatest()) {
        setIsLoadingMore(false);
        setIsMatchesLoading(false);
      }
    }
  }, [token, hideDone, sort, competitionIds, search, fromDay, toDay, signOutIfCurrent]);

  // Matches ticked since the last fetch are still in `matches` (the server filtered them out only
  // for later requests): hide them here so they disappear at once.
  const visibleMatches = hideDone ? matches.filter(match => !match.is_done) : matches;
  // The server counted before those ticks: with "Hide Completed" on, each one is one fewer.
  const shownTotal =
    total === null ? null : Math.max(0, total - (hideDone ? matches.length - visibleMatches.length : 0));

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


  // Also re-runs when "Hide Completed", the sort, the competition or the search changes:
  // fetchMatches depends on them, so this one effect reloads the list for all of them (a second
  // effect on [hideDone] used to fetch it twice).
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
      // The next sign-in starts unfiltered: a competition kept from this session would stay
      // applied with no select to clear it if that session's GET /competitions fails.
      setSort('date_desc');
      setCompetitionIds([]);
      setCompetitionsOpen(false);
      setCompetitions(null);
      setSearchText('');
      setSearch('');
      setLoadedSearch(null);
      setDateFrom('');
      setDateTo('');
      setTotal(null);
    }
  }, [token]);

  // The search follows the box SEARCH_DELAY_MS after the last keystroke. Text that trims to the
  // current search (a trailing space) leaves `search` as it is, so it sends nothing.
  useEffect(() => {
    const timer = setTimeout(() => setSearch(searchText.trim()), SEARCH_DELAY_MS);
    return () => clearTimeout(timer);
  }, [searchText]);

  // The competitions for the filter. Any failure (a 401 included: the match list handles that,
  // or a backend from before #54 answering 404) just leaves the filter out.
  useEffect(() => {
    if (!token) return;
    let current = true;
    api.GET('/competitions', { headers: authHeader(token) })
      .then(({ data }) => {
        if (current) setCompetitions(data ?? null);
      })
      .catch((error) => {
        console.error("Failed to fetch competitions:", error);
        if (current) setCompetitions(null);
      });
    return () => {
      current = false;
    };
  }, [token]);

  if (!token) {
      return (
        <div className="flex flex-col items-center justify-center min-h-screen bg-sky-200">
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

  // The light blue fills the whole window, like the sign-in screen; the list stays a centred,
  // readable column (max-w-4xl), and the header is as wide as it needs (see below).
  return (
    <div className="min-h-screen bg-sky-200">
      <main className="max-w-6xl mx-auto p-8">

        {/* The header is as wide as the title and controls need, and at least as wide as the list below
            (max-w-4xl, 56rem); the title and controls sit together in its middle, with the same 24px
            gap between the title and each control (gap-x-6 here and in the controls), and the title
            stays on one line (#77). On a narrow window the controls wrap below the title instead of
            the title wrapping. Who is signed in is in the account menu. */}
        <div className="relative mx-auto flex w-fit max-w-full min-w-[min(56rem,100%)] flex-wrap justify-center items-center gap-x-6 gap-y-4 mb-4 border-b border-slate-400 pb-2">
          {/* The user's own icon (the one on their tab), large, in the margins on both sides of the
              header; nothing until they upload one, since the app has no default icon. Absolute, so
              the title and controls lay out as if it weren't there. Shown only on windows of 1400px
              and up: the header is at most 1088px wide and each icon needs 144px beside it (24px out
              from the header), so on a narrower window they would run off the edges and the right one
              would add a sideways scrollbar (#77). Centred 16px below the header's middle (mt-4): the
              header is a single short row, and centred on it the top of the icon was cut off by the
              top of the window. A data URL, so unoptimized (no image optimiser). alt is empty because
              the title names the app. */}
          {iconUrl && (
            <>
              <Image src={iconUrl} alt="" width={120} height={120} unoptimized className="absolute right-full top-1/2 mr-6 mt-4 hidden h-30 w-30 -translate-y-1/2 min-[1400px]:block" />
              <Image src={iconUrl} alt="" width={120} height={120} unoptimized className="absolute left-full top-1/2 ml-6 mt-4 hidden h-30 w-30 -translate-y-1/2 min-[1400px]:block" />
            </>
          )}
          <h1 className="whitespace-nowrap text-3xl font-bold text-blue-800 tracking-tight">Matches Queue</h1>
          
          {/* Wraps on a narrow window: on a phone the five controls are wider than the screen, and the
              page scrolled sideways onto white. */}
          <div className="flex flex-wrap items-center gap-x-6 gap-y-3">

            <div className="flex items-center gap-2">
              <input
                type="checkbox"
                id="hideDone"
                checked={hideDone}
                onChange={(e) => setHideDone(e.target.checked)}
                className="w-4 h-4 rounded border-slate-300 text-blue-600 focus:ring-blue-500 cursor-pointer"
              />
              <label htmlFor="hideDone" className="text-xs font-bold text-slate-600 uppercase tracking-wider cursor-pointer select-none">
                Hide Completed
              </label>
            </div>

            <div className="flex items-center gap-2">
              <input
                type="checkbox"
                id="hideScores"
                checked={hideScores}
                onChange={(e) => setHideScores(e.target.checked)}
                className="w-4 h-4 rounded border-slate-300 text-blue-600 focus:ring-blue-500 cursor-pointer"
              />
              <label htmlFor="hideScores" className="text-xs font-bold text-slate-600 uppercase tracking-wider cursor-pointer select-none">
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
            
            {/* Add/Change Icon, Reset Icon, Delete Account and Sign Out, with who is signed in. */}
            <AccountMenu onDeleteAccount={deleteAccount} />
          </div>
        </div>

        <div className="max-w-4xl mx-auto">
        {/* Each label sits above its control, so the five filters fit on one line in the 896px
            column (beside them they needed about 1066px); the search box takes the rest of the
            line. On a narrow window they still wrap. */}
        <div className="flex flex-wrap items-end gap-x-5 gap-y-3 mb-6">
          <div className="flex flex-col gap-1">
            <label htmlFor="sort" className="text-[10px] font-bold text-slate-600 uppercase tracking-wider">
              Sort
            </label>
            <Select
              id="sort"
              value={sort}
              onChange={(e) => setSort(e.target.value as MatchSort)}
            >
              <option value="date_desc">Newest first</option>
              <option value="date_asc">Oldest first</option>
            </Select>
          </div>

          {competitions && competitions.length > 0 && (
            <div className="flex flex-col gap-1">
              <label htmlFor="competition" className="text-[10px] font-bold text-slate-600 uppercase tracking-wider">
                Competition
              </label>
              <div className="relative">
                <button
                  id="competition"
                  type="button"
                  aria-expanded={competitionsOpen}
                  aria-controls="competition-options"
                  onClick={() => setCompetitionsOpen((open) => !open)}
                  className="min-w-40 rounded-md border border-slate-300 bg-white px-3 py-2 text-left text-sm text-slate-700 shadow-sm"
                >
                  {competitionIds.length === 0
                    ? 'All competitions'
                    : competitionIds.length === 1
                      ? competitions.find((c) => c.external_id === competitionIds[0])?.name
                      : `${competitionIds.length} competitions`}
                </button>
                {competitionsOpen && (
                  <fieldset
                    id="competition-options"
                    className="absolute left-0 top-full z-20 mt-1 max-h-64 min-w-full overflow-y-auto rounded-md border border-slate-300 bg-white p-2 shadow-lg"
                  >
                    <legend className="sr-only">Filter by competition</legend>
                    {competitions.map((competition) => (
                      <label key={competition.external_id} className="flex cursor-pointer items-center gap-2 whitespace-nowrap px-2 py-1.5 text-sm text-slate-700 hover:bg-slate-100">
                        <input
                          type="checkbox"
                          checked={competitionIds.includes(competition.external_id)}
                          onChange={(event) => setCompetitionIds((selected) =>
                            event.target.checked
                              ? [...selected, competition.external_id]
                              : selected.filter((id) => id !== competition.external_id),
                          )}
                        />
                        {competition.name}
                      </label>
                    ))}
                    <button
                      type="button"
                      className="mt-1 w-full border-t border-slate-200 px-2 pt-2 text-left text-xs font-semibold text-blue-700"
                      onClick={() => setCompetitionIds([])}
                    >
                      Clear selection
                    </button>
                  </fieldset>
                )}
              </div>
            </div>
          )}

          {/* A day picked after the other box's day moves that one along, so the range is never
              backwards (the backend would answer 422). min/max stop most such picks anyway. */}
          <div className="flex flex-col gap-1">
            <label htmlFor="dateFrom" className="text-[10px] font-bold text-slate-600 uppercase tracking-wider">
              From
            </label>
            <input
              id="dateFrom"
              type="date"
              value={dateFrom}
              max={toDay || undefined}
              onChange={(e) => {
                const day = e.target.value;
                setDateFrom(day);
                if (usableDay(day) && toDay && usableDay(day) > toDay) setDateTo(day);
              }}
              className="text-sm rounded-lg border border-slate-300 bg-white px-2 py-1 text-slate-700"
            />
          </div>

          <div className="flex flex-col gap-1">
            <label htmlFor="dateTo" className="text-[10px] font-bold text-slate-600 uppercase tracking-wider">
              To
            </label>
            <input
              id="dateTo"
              type="date"
              value={dateTo}
              min={fromDay || undefined}
              onChange={(e) => {
                const day = e.target.value;
                setDateTo(day);
                if (usableDay(day) && fromDay && usableDay(day) < fromDay) setDateFrom(day);
              }}
              className="text-sm rounded-lg border border-slate-300 bg-white px-2 py-1 text-slate-700"
            />
          </div>

          <div className="flex min-w-40 flex-1 flex-col gap-1">
            <label htmlFor="search" className="text-[10px] font-bold text-slate-600 uppercase tracking-wider">
              Search teams
            </label>
            <input
              id="search"
              type="search"
              value={searchText}
              maxLength={50}
              placeholder="e.g. Chelsea"
              onChange={(e) => setSearchText(e.target.value)}
              className="w-full text-sm rounded-lg border border-slate-300 bg-white px-2 py-1 text-slate-700"
            />
          </div>
        </div>

        {/* loadedSearch is null while a first page loads: the old list's length mustn't show over
            the new filters' total ("Showing 20 of 3") if the count answers first. */}
        {shownTotal !== null && loadedSearch !== null && matches.length > 0 && (
          <p className="mb-3 text-xs font-medium text-slate-600">
            Showing {visibleMatches.length} of {shownTotal} {shownTotal === 1 ? 'match' : 'matches'}
          </p>
        )}

        <div className="grid gap-3 mb-8">
          {isMatchesLoading && visibleMatches.length === 0 ? (
            <div className="flex items-center justify-center rounded-2xl border border-slate-200 bg-white p-10 text-slate-500">
              <div className="flex items-center gap-3">
                <span className="h-5 w-5 animate-spin rounded-full border-2 border-slate-300 border-t-blue-600" />
                <span className="text-sm font-medium">Loading matches...</span>
              </div>
            </div>
          ) : loadedSearch === search && !isMatchesLoading && matches.length === 0 ? (
            // `matches`, not `visibleMatches`: with "Hide Completed" on, ticking every loaded match
            // empties the visible list, but Load More is still there for the rest.
            <p className="rounded-2xl border border-slate-200 bg-white p-10 text-center text-sm font-medium text-slate-500">
              {loadedSearch === '' ? 'No matches.' : `No matches for "${loadedSearch}".`}
            </p>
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

      {hasMore && matches.length > 0 && (
        <div className="flex flex-col items-center gap-3 pb-12">
          <button
            onClick={handleLoadMore}
            disabled={isLoadingMore}
            className="px-8 py-3 bg-blue-600 text-white rounded-full font-semibold shadow-lg hover:bg-blue-700 disabled:bg-slate-300 transition-all"
          >
            {isLoadingMore ? 'Loading...' : 'Load More'}
          </button>
          {loadMoreError && (
            <p role="alert" className="text-sm font-medium text-red-700">
              {loadMoreError}
            </p>
          )}
        </div>
      )}
        </div>

      </main>
    </div>
    );
  }
