import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { delay, http, HttpResponse } from 'msw';
import { describe, expect, it, vi } from 'vitest';
import Home from '../app/page';
import { UserProvider } from '../context/UserContext';
import type { Match } from '../types/matches';
import { API, ICON_URL, makeMatch, server, signIn, TOKEN } from './server';

const MATCHES = [
  makeMatch({ external_id: 1, home_team: { external_id: 11, name: 'Alder Town', short_name: 'Alder', tla: 'ALD' } }),
  makeMatch({ external_id: 2, home_team: { external_id: 12, name: 'Birch Rovers', short_name: 'Birch', tla: 'BIR' }, is_done: true }),
  makeMatch({ external_id: 3, home_team: { external_id: 13, name: 'Cedar City', short_name: 'Cedar', tla: 'CED' } }),
];

const COMPETITIONS = [
  { external_id: 2002, name: 'Bundesliga', code: 'BL1' },
  { external_id: 2021, name: 'Premier League', code: 'PL' },
];

// The backend's search (#74): the home or away team's name, short name or tla contains it.
function matchesSearch(match: Match, search: string | null): boolean {
  if (search === null) return true;
  const text = search.toLowerCase();
  return [match.home_team, match.away_team].some((team) =>
    [team.name, team.short_name, team.tla].some((field) => field?.toLowerCase().includes(text)),
  );
}

// The backend's list filters, as GET /matches and GET /matches/count apply them: hide_done,
// search and the date range (#80; date_from included, date_to not).
function filterRows(rows: Match[], query: URLSearchParams): Match[] {
  const from = query.get('date_from');
  const to = query.get('date_to');
  return rows
    .filter((m) => !(query.get('hide_done') === 'true' && m.is_done))
    .filter((m) => {
      const competitions = query.getAll('competition_id');
      return competitions.length === 0 || competitions.includes(String(m.competition.external_id));
    })
    .filter((m) => matchesSearch(m, query.get('search')))
    .filter((m) => from === null || Date.parse(m.utc_date) >= Date.parse(from))
    .filter((m) => to === null || Date.parse(m.utc_date) < Date.parse(to));
}

// The GET /matches/count query strings, in order, since fakeBackend() or pagedBackend() last ran.
let countRequests: string[] = [];

// A backend that keeps each match's status and honours hide_done and search, as GET /matches does.
// Returns the list of GET /matches query strings, in order.
function fakeBackend() {
  const done = new Map(MATCHES.map((m) => [m.external_id, m.is_done]));
  const matchRequests: string[] = [];
  countRequests = [];
  server.use(
    http.get(`${API}/matches`, ({ request }) => {
      const query = new URL(request.url).searchParams;
      matchRequests.push(query.toString());
      return HttpResponse.json(
        filterRows(MATCHES.map((m) => ({ ...m, is_done: done.get(m.external_id)! })), query),
      );
    }),
    http.get(`${API}/matches/count`, ({ request }) => {
      const query = new URL(request.url).searchParams;
      countRequests.push(query.toString());
      const rows = filterRows(MATCHES.map((m) => ({ ...m, is_done: done.get(m.external_id)! })), query);
      return HttpResponse.json({ count: rows.length });
    }),
    http.get(`${API}/competitions`, () => HttpResponse.json(COMPETITIONS)),
    http.post(`${API}/matches/:id/status`, ({ params, request }) => {
      done.set(Number(params.id), new URL(request.url).searchParams.get('is_done') === 'true');
      return HttpResponse.json({ message: 'ok' });
    }),
    http.get(`${API}/api/matches/sync/status`, () =>
      HttpResponse.json({ last_run_at: '2026-12-11T08:00:00Z', is_fresh: true, status: 'SUCCESS' }),
    ),
    http.get(`${API}/competitions`, () => HttpResponse.json(COMPETITIONS)),
  );
  return matchRequests;
}

// Sign Out, Delete Account and the icon buttons are in the account menu at the top right.
async function openAccountMenu() {
  await userEvent.click(await screen.findByRole('button', { name: 'Account menu' }));
}

describe('match list page', () => {
  it("shows the user's own icon on both sides of the \"Matches Queue\" header", async () => {
    signIn({ icon: ICON_URL });
    fakeBackend();
    const { container } = render(<UserProvider><Home /></UserProvider>);

    const title = await screen.findByRole('heading', { level: 1, name: 'Matches Queue' });
    // Decorative (alt=""), so they have no accessible role; they are the page's only images (the
    // account menu's button shows a letter, not the icon).
    await waitFor(() => expect(container.querySelectorAll('img')).toHaveLength(2));
    const images = [...container.querySelectorAll('img')];
    const header = title.closest('div.relative');
    for (const image of images) {
      expect(image).toHaveAttribute('src', ICON_URL);
      expect(image).toHaveAttribute('alt', '');
      expect(header).toContainElement(image);
      // Only on windows wide enough for both, so neither adds a sideways scrollbar (#77).
      expect(image).toHaveClass('hidden', 'min-[1400px]:block');
    }
    expect(images.map((image) => image.className)).toEqual([
      expect.stringContaining('right-full'),
      expect.stringContaining('left-full'),
    ]);
  });

  it('shows no icon in the header until the user uploads one (there is no default)', async () => {
    signIn();
    fakeBackend();
    const { container } = render(<UserProvider><Home /></UserProvider>);

    // The account menu's button shows the email's first letter once the profile has loaded.
    await waitFor(async () => expect(await screen.findByRole('button', { name: 'Account menu' })).toHaveTextContent('F'));
    expect(container.querySelectorAll('img')).toHaveLength(0);
    await openAccountMenu();
    expect(screen.getByRole('button', { name: 'Add Icon' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Reset Icon' })).not.toBeInTheDocument();
  });

  it('shows the signed-in email in the account menu, not under the title, and not after signing out (#73)', async () => {
    signIn({ email: 'fan@example.com' });
    fakeBackend();
    render(<UserProvider><Home /></UserProvider>);

    await screen.findByRole('heading', { level: 1, name: 'Matches Queue' });
    await waitFor(async () => expect(await screen.findByRole('button', { name: 'Account menu' })).toHaveTextContent('F'));
    expect(screen.queryByText(/Signed in as fan@example\.com/)).not.toBeInTheDocument();
    await openAccountMenu();
    const line = screen.getByText('fan@example.com');
    expect(line).toBeVisible();
    expect(line).toHaveAttribute('title', 'fan@example.com');

    await userEvent.click(screen.getByRole('button', { name: 'Sign Out' }));
    await screen.findByText('Login or create an account to view your matches.');
    expect(screen.queryByText(/fan@example\.com/)).not.toBeInTheDocument();
  });

  it('signs out when loading matches returns 401', async () => {
    signIn();
    fakeBackend();
    server.use(
      http.get(`${API}/matches`, () =>
        HttpResponse.json({ detail: 'Could not validate credentials' }, { status: 401 }),
      ),
    );
    render(<UserProvider><Home /></UserProvider>);

    expect(await screen.findByText('Login or create an account to view your matches.')).toBeInTheDocument();
    expect(localStorage.getItem('soccer_access_token')).toBeNull();
  });

  it("doesn't let a stale match-list 401 sign out a newer session", async () => {
    signIn();
    let markOldRequestStarted!: () => void;
    const oldRequestStarted = new Promise<void>((resolve) => (markOldRequestStarted = resolve));
    let failOldRequest!: () => void;
    const oldRequest = new Promise<void>((resolve) => (failOldRequest = resolve));
    server.use(
      http.get(`${API}/matches`, async ({ request }) => {
        if (request.headers.get('Authorization') === `Bearer ${TOKEN}`) {
          markOldRequestStarted();
          await oldRequest;
          return HttpResponse.json({ detail: 'Could not validate credentials' }, { status: 401 });
        }
        return HttpResponse.json([makeMatch({
          external_id: 9,
          home_team: { external_id: 19, name: 'New Session FC', short_name: 'New Session', tla: 'NEW' },
        })]);
      }),
      http.get(`${API}/users/me`, ({ request }) => {
        const authorization = request.headers.get('Authorization');
        const isCurrentSession = authorization === `Bearer ${TOKEN}` || authorization === 'Bearer new-token';
        return HttpResponse.json({
          id: authorization === 'Bearer new-token' ? 2 : 1,
          email: authorization === 'Bearer new-token' ? 'new@example.com' : 'fan@example.com',
          hide_scores: false,
        }, { status: isCurrentSession ? 200 : 401 });
      }),
      http.get(`${API}/api/matches/sync/status`, () =>
        HttpResponse.json({ last_run_at: null, is_fresh: false, status: null }),
      ),
      http.get(`${API}/competitions`, () => HttpResponse.json(COMPETITIONS)),
    );
    render(<UserProvider><Home /></UserProvider>);

    await oldRequestStarted;
    act(() => {
      localStorage.setItem('soccer_access_token', 'new-token');
      window.dispatchEvent(new StorageEvent('storage', { key: 'soccer_access_token' }));
    });
    expect(await screen.findByText('New Session')).toBeInTheDocument();

    failOldRequest();
    await delay(20);

    expect(localStorage.getItem('soccer_access_token')).toBe('new-token');
    expect(screen.getByText('New Session')).toBeInTheDocument();
  });

  it('"Hide Completed" asks for hide_done=true once and hides the done match', async () => {
    signIn();
    const matchRequests = fakeBackend();
    render(<UserProvider><Home /></UserProvider>);

    expect(await screen.findByText('Birch')).toBeInTheDocument();
    expect(matchRequests).toEqual(['limit=20&hide_done=false&sort=date_desc']);

    await userEvent.click(screen.getByLabelText('Hide Completed'));

    await waitFor(() => expect(screen.queryByText('Birch')).not.toBeInTheDocument());
    expect(screen.getByText('Alder')).toBeInTheDocument();
    expect(screen.getByText('Cedar')).toBeInTheDocument();
    await delay(100); // let any second request arrive before counting
    expect(matchRequests).toEqual([
      'limit=20&hide_done=false&sort=date_desc',
      'limit=20&hide_done=true&sort=date_desc',
    ]);
  });

  it('with "Hide Completed" on, a match ticked done disappears at once', async () => {
    signIn();
    fakeBackend();
    render(<UserProvider><Home /></UserProvider>);
    await userEvent.click(await screen.findByLabelText('Hide Completed'));
    await waitFor(() => expect(screen.queryByText('Birch')).not.toBeInTheDocument());

    await userEvent.click(screen.getByLabelText('Mark Cedar vs Eastfield as done'));

    expect(screen.queryByText('Cedar')).not.toBeInTheDocument();
    expect(screen.getByText('Alder')).toBeInTheDocument();
  });

  it('with "Hide Completed" on, Load More after ticking a match skips none (#48)', async () => {
    signIn();
    pagedBackend(25);
    render(<UserProvider><Home /></UserProvider>);
    await userEvent.click(await screen.findByLabelText('Hide Completed'));
    await waitFor(() => expect(screen.getByText('Team 20')).toBeInTheDocument());
    expect(screen.queryByText('Team 21')).not.toBeInTheDocument();

    await userEvent.click(screen.getByLabelText('Mark Team 1 vs Eastfield as done'));
    await waitFor(() => expect(screen.queryByText('Team 1')).not.toBeInTheDocument());
    await userEvent.click(screen.getByRole('button', { name: 'Load More' }));

    // Every match but the ticked one, 2 to 25, with none skipped.
    for (let n = 2; n <= 25; n++) {
      expect(await screen.findByText(`Team ${n}`)).toBeInTheDocument();
    }
  });

  it('Load More sends the last match fetched as the cursor, here a ticked one that is hidden', async () => {
    signIn();
    const matchRequests = pagedBackend(25);
    render(<UserProvider><Home /></UserProvider>);
    await userEvent.click(await screen.findByLabelText('Hide Completed'));
    await waitFor(() => expect(screen.getByText('Team 20')).toBeInTheDocument());

    await userEvent.click(screen.getByLabelText('Mark Team 20 vs Eastfield as done'));
    await waitFor(() => expect(screen.queryByText('Team 20')).not.toBeInTheDocument());
    await userEvent.click(screen.getByRole('button', { name: 'Load More' }));

    expect(await screen.findByText('Team 21')).toBeInTheDocument();
    expect(screen.getByText('Team 25')).toBeInTheDocument();
    expect(screen.queryByText('Team 20')).not.toBeInTheDocument();
    // Team 20 (external_id 120) kicks off at 15:06 UTC; the time goes back as the API sent it.
    expect(matchRequests.at(-1)).toBe(
      'limit=20&hide_done=true&sort=date_desc&before_utc_date=2026-12-06T15%3A06%3A00Z&before_match_id=120',
    );
  });

  it('"Oldest first" asks for sort=date_asc once and shows the oldest match first (#54)', async () => {
    signIn();
    const matchRequests = pagedBackend(25);
    render(<UserProvider><Home /></UserProvider>);
    await waitFor(() => expect(screen.getByText('Team 1')).toBeInTheDocument());

    await userEvent.selectOptions(screen.getByLabelText('Sort'), 'Oldest first');

    expect(await screen.findByText('Team 25')).toBeInTheDocument();
    expect(screen.queryByText('Team 1')).not.toBeInTheDocument();
    expect(screen.getAllByLabelText(/^Mark Team/)[0]).toHaveAccessibleName('Mark Team 25 vs Eastfield as done');
    await delay(100); // let any second request arrive before counting
    expect(matchRequests).toEqual([
      'limit=20&hide_done=false&sort=date_desc',
      'limit=20&hide_done=false&sort=date_asc',
    ]);
  });

  it('oldest first, Load More sends the last match fetched as an after_* cursor and skips none', async () => {
    signIn();
    const matchRequests = pagedBackend(25);
    render(<UserProvider><Home /></UserProvider>);
    await userEvent.selectOptions(await screen.findByLabelText('Sort'), 'Oldest first');
    await waitFor(() => expect(screen.getByText('Team 6')).toBeInTheDocument());
    expect(screen.queryByText('Team 5')).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Load More' }));

    for (let n = 1; n <= 25; n++) {
      expect(await screen.findByText(`Team ${n}`)).toBeInTheDocument();
    }
    // Team 6 (external_id 106), the 20th oldest, kicks off at 15:20 UTC.
    expect(matchRequests.at(-1)).toBe(
      'limit=20&hide_done=false&sort=date_asc&after_utc_date=2026-12-06T15%3A20%3A00Z&after_match_id=106',
    );
  });

  it('multiple competitions are sent as repeated competition_id values and can be cleared (#84)', async () => {
    signIn();
    const matchRequests = fakeBackend();
    render(<UserProvider><Home /></UserProvider>);
    await userEvent.click(await screen.findByLabelText('Competition'));
    await userEvent.click(screen.getByRole('checkbox', { name: 'Bundesliga' }));
    await waitFor(() => expect(matchRequests).toHaveLength(2));
    await userEvent.click(screen.getByRole('checkbox', { name: 'Premier League' }));
    await waitFor(() => expect(matchRequests).toHaveLength(3));
    await userEvent.click(screen.getByRole('button', { name: 'Clear selection' }));
    await waitFor(() => expect(matchRequests).toHaveLength(4));

    expect(matchRequests).toEqual([
      'limit=20&hide_done=false&sort=date_desc',
      'limit=20&hide_done=false&sort=date_desc&competition_id=2002',
      'limit=20&hide_done=false&sort=date_desc&competition_id=2002&competition_id=2021',
      'limit=20&hide_done=false&sort=date_desc',
    ]);
  });

  it('without competitions (a failed GET /competitions) the filter is left out and matches still load', async () => {
    signIn();
    fakeBackend();
    server.use(
      http.get(`${API}/competitions`, () => HttpResponse.json({ detail: 'Not Found' }, { status: 404 })),
    );
    render(<UserProvider><Home /></UserProvider>);

    expect(await screen.findByText('Birch')).toBeInTheDocument();
    await delay(50);
    expect(screen.queryByLabelText('Competition')).not.toBeInTheDocument();
    expect(screen.getByLabelText('Sort')).toBeInTheDocument();
    expect(localStorage.getItem('soccer_access_token')).toBe(TOKEN);
  });

  it("a late answer for the previous competition doesn't replace the current list", async () => {
    signIn();
    fakeBackend();
    let releaseBundesliga!: () => void;
    const bundesligaHeld = new Promise<void>((resolve) => (releaseBundesliga = resolve));
    let bundesligaAnswered!: () => void;
    const bundesligaDone = new Promise<void>((resolve) => (bundesligaAnswered = resolve));
    server.use(
      http.get(`${API}/matches`, async ({ request }) => {
        if (new URL(request.url).searchParams.getAll('competition_id').includes('2002')) {
          await bundesligaHeld;
          bundesligaAnswered();
          return HttpResponse.json([makeMatch({
            external_id: 77,
            home_team: { external_id: 70, name: 'Late Bundesliga FC', short_name: 'Late Bundesliga', tla: 'LBF' },
          })]);
        }
        return HttpResponse.json(MATCHES);
      }),
    );
    render(<UserProvider><Home /></UserProvider>);
    const filter = await screen.findByLabelText('Competition');
    await screen.findByText('Alder');

    await userEvent.click(filter);
    await userEvent.click(screen.getByRole('checkbox', { name: 'Bundesliga' }));
    await userEvent.click(screen.getByRole('checkbox', { name: 'Bundesliga' }));
    expect(await screen.findByText('Alder')).toBeInTheDocument();

    releaseBundesliga();
    await bundesligaDone;
    await delay(20);

    expect(screen.queryByText('Late Bundesliga')).not.toBeInTheDocument();
    expect(screen.getByText('Alder')).toBeInTheDocument();
  });

  it("a late Load More from before a sort change isn't appended to the new order", async () => {
    signIn();
    const matchRequests = pagedBackend(25);
    let releaseLoadMore!: () => void;
    const loadMoreHeld = new Promise<void>((resolve) => (releaseLoadMore = resolve));
    let loadMoreAnswered!: () => void;
    const loadMoreDone = new Promise<void>((resolve) => (loadMoreAnswered = resolve));
    server.use(
      http.get(`${API}/matches`, async ({ request }) => {
        const query = new URL(request.url).searchParams;
        if (query.get('before_match_id') === null) return undefined; // pagedBackend answers
        matchRequests.push(query.toString());
        await loadMoreHeld;
        loadMoreAnswered();
        return HttpResponse.json([makeMatch({
          external_id: 99,
          home_team: { external_id: 90, name: 'Late Page FC', short_name: 'Late Page', tla: 'LPF' },
        })]);
      }),
    );
    render(<UserProvider><Home /></UserProvider>);
    await waitFor(() => expect(screen.getByText('Team 20')).toBeInTheDocument());

    await userEvent.click(screen.getByRole('button', { name: 'Load More' }));
    await waitFor(() => expect(matchRequests.at(-1)).toContain('before_match_id=120'));
    await userEvent.selectOptions(screen.getByLabelText('Sort'), 'Oldest first');
    expect(await screen.findByText('Team 25')).toBeInTheDocument();

    releaseLoadMore();
    await loadMoreDone;
    await delay(20);

    expect(screen.queryByText('Late Page')).not.toBeInTheDocument();
    expect(screen.getAllByLabelText(/^Mark /)).toHaveLength(20);
    expect(screen.getByRole('button', { name: 'Load More' })).toBeEnabled();
  });

  it('signing out resets the sort and selected competitions for the next sign-in', async () => {
    signIn();
    const matchRequests = fakeBackend();
    render(<UserProvider><Home /></UserProvider>);
    await userEvent.click(await screen.findByLabelText('Competition'));
    await userEvent.click(screen.getByRole('checkbox', { name: 'Bundesliga' }));
    await userEvent.selectOptions(screen.getByLabelText('Sort'), 'Oldest first');
    await waitFor(() => expect(matchRequests.at(-1)).toBe(
      'limit=20&hide_done=false&sort=date_asc&competition_id=2002',
    ));

    await openAccountMenu();
    await userEvent.click(screen.getByRole('button', { name: 'Sign Out' }));
    await screen.findByText('Login or create an account to view your matches.');
    act(() => {
      localStorage.setItem('soccer_access_token', TOKEN);
      window.dispatchEvent(new StorageEvent('storage', { key: 'soccer_access_token' }));
    });

    await waitFor(() => expect(matchRequests.at(-1)).toBe('limit=20&hide_done=false&sort=date_desc'));
    expect(await screen.findByLabelText('Competition')).toHaveValue('');
    expect(screen.getByLabelText('Sort')).toHaveValue('date_desc');
  });

  it('with "Hide Completed" on, ticking every loaded match keeps Load More, which loads the next page (#67)', async () => {
    signIn();
    pagedBackend(25);
    render(<UserProvider><Home /></UserProvider>);
    await userEvent.click(await screen.findByLabelText('Hide Completed'));
    await waitFor(() => expect(screen.getByText('Team 20')).toBeInTheDocument());

    for (let n = 1; n <= 20; n++) {
      await userEvent.click(screen.getByLabelText(`Mark Team ${n} vs Eastfield as done`));
    }
    expect(screen.queryAllByLabelText(/^Mark Team/)).toHaveLength(0);
    await userEvent.click(screen.getByRole('button', { name: 'Load More' }));

    for (let n = 21; n <= 25; n++) {
      expect(await screen.findByText(`Team ${n}`)).toBeInTheDocument();
    }
    expect(screen.queryByText('Team 1')).not.toBeInTheDocument();
  });

  it.each([
    ['a 500', () => HttpResponse.json({ detail: 'Internal Server Error' }, { status: 500 })],
    ['a network error', () => HttpResponse.error()],
  ])('a Load More that fails with %s keeps the list, shows an error, and a retry works (#67)', async (_, failure) => {
    signIn();
    pagedBackend(25);
    render(<UserProvider><Home /></UserProvider>);
    await waitFor(() => expect(screen.getByText('Team 20')).toBeInTheDocument());
    vi.spyOn(console, 'error').mockImplementation(() => {});
    server.use(http.get(`${API}/matches`, failure, { once: true }));

    await userEvent.click(screen.getByRole('button', { name: 'Load More' }));

    expect(await screen.findByRole('alert')).toHaveTextContent("Couldn't load more matches. Try again.");
    expect(screen.getAllByLabelText(/^Mark Team/)).toHaveLength(20);
    expect(screen.getByText('Team 1')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: 'Load More' }));

    expect(await screen.findByText('Team 25')).toBeInTheDocument();
    expect(screen.getAllByLabelText(/^Mark Team/)).toHaveLength(25);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('a Load More error goes away when the sort changes', async () => {
    signIn();
    pagedBackend(25);
    render(<UserProvider><Home /></UserProvider>);
    await waitFor(() => expect(screen.getByText('Team 20')).toBeInTheDocument());
    vi.spyOn(console, 'error').mockImplementation(() => {});
    server.use(http.get(`${API}/matches`, () => HttpResponse.error(), { once: true }));
    await userEvent.click(screen.getByRole('button', { name: 'Load More' }));
    await screen.findByRole('alert');

    await userEvent.selectOptions(screen.getByLabelText('Sort'), 'Oldest first');

    expect(await screen.findByText('Team 25')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('signs out when Load More returns 401', async () => {
    signIn();
    pagedBackend(25);
    render(<UserProvider><Home /></UserProvider>);
    await waitFor(() => expect(screen.getByText('Team 20')).toBeInTheDocument());
    server.use(
      http.get(`${API}/matches`, () =>
        HttpResponse.json({ detail: 'Could not validate credentials' }, { status: 401 }), { once: true },
      ),
    );

    await userEvent.click(screen.getByRole('button', { name: 'Load More' }));

    expect(await screen.findByText('Login or create an account to view your matches.')).toBeInTheDocument();
    expect(localStorage.getItem('soccer_access_token')).toBeNull();
  });

  it('hides Load More after a short last page (#67)', async () => {
    signIn();
    pagedBackend(25);
    render(<UserProvider><Home /></UserProvider>);
    await waitFor(() => expect(screen.getByText('Team 20')).toBeInTheDocument());

    await userEvent.click(screen.getByRole('button', { name: 'Load More' }));

    expect(await screen.findByText('Team 25')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Load More' })).not.toBeInTheDocument();
  });

  it('shows no Load More when the first page is short', async () => {
    signIn();
    fakeBackend();
    render(<UserProvider><Home /></UserProvider>);

    expect(await screen.findByText('Cedar')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Load More' })).not.toBeInTheDocument();
  });

  it('a search typed in the box is sent once, after the pause, and reloads from page 1 (#74)', async () => {
    signIn();
    const matchRequests = fakeBackend();
    render(<UserProvider><Home /></UserProvider>);
    await screen.findByText('Cedar');

    await userEvent.type(screen.getByLabelText('Search teams'), ' bir ');

    await waitFor(() => expect(screen.queryByText('Cedar')).not.toBeInTheDocument());
    expect(screen.getByText('Birch')).toBeInTheDocument();
    expect(screen.queryByText('Alder')).not.toBeInTheDocument();
    // One request for the typed word, trimmed, and as a first page: no cursor.
    expect(matchRequests.filter((q) => q.includes('search='))).toEqual([
      'limit=20&hide_done=false&sort=date_desc&search=bir',
    ]);
  });

  it('clearing the search box shows every match again (#74)', async () => {
    signIn();
    const matchRequests = fakeBackend();
    render(<UserProvider><Home /></UserProvider>);
    const box = await screen.findByLabelText('Search teams');
    await userEvent.type(box, 'cedar');
    await waitFor(() => expect(screen.queryByText('Alder')).not.toBeInTheDocument());

    await userEvent.clear(box);

    expect(await screen.findByText('Alder')).toBeInTheDocument();
    expect(screen.getByText('Birch')).toBeInTheDocument();
    expect(matchRequests.at(-1)).toBe('limit=20&hide_done=false&sort=date_desc');
  });

  it('Load More keeps the search (#74)', async () => {
    signIn();
    const matchRequests = pagedBackend(25);
    render(<UserProvider><Home /></UserProvider>);
    await waitFor(() => expect(screen.getByText('Team 20')).toBeInTheDocument());
    await userEvent.type(screen.getByLabelText('Search teams'), 'team');
    await waitFor(() => expect(matchRequests.at(-1)).toContain('search=team'));

    await userEvent.click(await screen.findByRole('button', { name: 'Load More' }));

    expect(await screen.findByText('Team 25')).toBeInTheDocument();
    expect(matchRequests.at(-1)).toBe(
      'limit=20&hide_done=false&sort=date_desc&search=team&before_utc_date=2026-12-06T15%3A06%3A00Z&before_match_id=120',
    );
  });

  it('a search with no results says so (#74)', async () => {
    signIn();
    fakeBackend();
    render(<UserProvider><Home /></UserProvider>);
    await screen.findByText('Cedar');

    await userEvent.type(screen.getByLabelText('Search teams'), 'zzz');

    expect(await screen.findByText('No matches for "zzz".')).toBeInTheDocument();
    expect(screen.queryByText('Cedar')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Load More' })).not.toBeInTheDocument();
  });

  it('a new search names itself in "No matches" only once its own answer is in (#74)', async () => {
    signIn();
    fakeBackend();
    render(<UserProvider><Home /></UserProvider>);
    const box = await screen.findByLabelText('Search teams');
    await userEvent.type(box, 'zzz');
    await screen.findByText('No matches for "zzz".');
    let release!: () => void;
    const held = new Promise<void>((resolve) => (release = resolve));
    server.use(http.get(`${API}/matches`, async () => {
      await held;
      return HttpResponse.json([]);
    }));

    await userEvent.type(box, 'z');
    // The held request is out: "Loading matches..." replaces the old message.
    expect(await screen.findByText('Loading matches...')).toBeInTheDocument();
    expect(screen.queryByText('No matches for "zzzz".')).not.toBeInTheDocument();

    release();
    expect(await screen.findByText('No matches for "zzzz".')).toBeInTheDocument();
  });

  it('an empty list says "No matches.", but a failed first page does not (#74)', async () => {
    signIn();
    fakeBackend();
    server.use(http.get(`${API}/matches`, () => HttpResponse.json([])));
    render(<UserProvider><Home /></UserProvider>);
    expect(await screen.findByText('No matches.')).toBeInTheDocument();

    vi.spyOn(console, 'error').mockImplementation(() => {});
    server.use(http.get(`${API}/matches`, () => HttpResponse.json({ detail: 'boom' }, { status: 500 })));
    await userEvent.click(screen.getByLabelText('Hide Completed'));

    await waitFor(() => expect(screen.queryByText('No matches.')).not.toBeInTheDocument());
    await delay(20);
    expect(screen.queryByText('No matches.')).not.toBeInTheDocument();
  });

  it('signing out clears the search for the next sign-in (#74)', async () => {
    signIn();
    const matchRequests = fakeBackend();
    render(<UserProvider><Home /></UserProvider>);
    await userEvent.type(await screen.findByLabelText('Search teams'), 'cedar');
    await waitFor(() => expect(matchRequests.at(-1)).toContain('search=cedar'));

    await openAccountMenu();
    await userEvent.click(screen.getByRole('button', { name: 'Sign Out' }));
    await screen.findByText('Login or create an account to view your matches.');
    act(() => {
      localStorage.setItem('soccer_access_token', TOKEN);
      window.dispatchEvent(new StorageEvent('storage', { key: 'soccer_access_token' }));
    });

    expect(await screen.findByText('Alder')).toBeInTheDocument();
    expect(screen.getByLabelText('Search teams')).toHaveValue('');
    expect(matchRequests.at(-1)).toBe('limit=20&hide_done=false&sort=date_desc');
    await delay(400); // past the debounce: nothing re-sends the old search
    expect(matchRequests.filter((q) => q.includes('search=')).length).toBe(1);
  });

  // The tests run in New York (vitest.config.mts), so a local day starts at 05:00Z in December.
  it('From and To send the start of the local "From" day and of the day after "To", to the list and the count (#80)', async () => {
    signIn();
    const matchRequests = fakeBackend();
    render(<UserProvider><Home /></UserProvider>);
    await screen.findByText('Cedar');

    fireEvent.change(screen.getByLabelText('From'), { target: { value: '2026-12-06' } });
    await waitFor(() => expect(matchRequests).toHaveLength(2));
    fireEvent.change(screen.getByLabelText('To'), { target: { value: '2026-12-06' } });
    await waitFor(() => expect(matchRequests).toHaveLength(3));

    const range = 'date_from=2026-12-06T05%3A00%3A00.000Z&date_to=2026-12-07T05%3A00%3A00.000Z';
    // A first page each time: no cursor.
    expect(matchRequests.slice(1)).toEqual([
      'limit=20&hide_done=false&sort=date_desc&date_from=2026-12-06T05%3A00%3A00.000Z',
      `limit=20&hide_done=false&sort=date_desc&${range}`,
    ]);
    await waitFor(() => expect(countRequests.at(-1)).toBe(`hide_done=false&${range}`));
    expect(await screen.findByText('Showing 3 of 3 matches')).toBeInTheDocument();
  });

  it('a late kick-off is in its local day: 20:00 in New York on 6 Dec is 01:00Z on 7 Dec (#80)', async () => {
    signIn();
    const late = makeMatch({ external_id: 7, utc_date: '2026-12-07T01:00:00Z', home_team: { external_id: 71, name: 'Late Kick FC', short_name: 'Late Kick', tla: 'LAT' } });
    const next = makeMatch({ external_id: 8, utc_date: '2026-12-07T15:00:00Z', home_team: { external_id: 81, name: 'Next Day FC', short_name: 'Next Day', tla: 'NXT' } });
    fakeBackend();
    server.use(
      http.get(`${API}/matches`, ({ request }) => HttpResponse.json(filterRows([next, late], new URL(request.url).searchParams))),
      http.get(`${API}/matches/count`, ({ request }) => HttpResponse.json({ count: filterRows([next, late], new URL(request.url).searchParams).length })),
    );
    render(<UserProvider><Home /></UserProvider>);
    await screen.findByText('Next Day');

    fireEvent.change(screen.getByLabelText('From'), { target: { value: '2026-12-06' } });
    fireEvent.change(screen.getByLabelText('To'), { target: { value: '2026-12-06' } });

    expect(await screen.findByText('Late Kick')).toBeInTheDocument();
    expect(screen.queryByText('Next Day')).not.toBeInTheDocument();
    expect(await screen.findByText('Showing 1 of 1 match')).toBeInTheDocument();
  });

  it('clearing a date box drops it from the request (#80)', async () => {
    signIn();
    const matchRequests = fakeBackend();
    render(<UserProvider><Home /></UserProvider>);
    await screen.findByText('Cedar');
    fireEvent.change(screen.getByLabelText('To'), { target: { value: '2026-12-05' } });
    expect(await screen.findByText('No matches.')).toBeInTheDocument();
    // No count line under "No matches.".
    expect(screen.queryByText(/^Showing/)).not.toBeInTheDocument();

    fireEvent.change(screen.getByLabelText('To'), { target: { value: '' } });

    expect(await screen.findByText('Cedar')).toBeInTheDocument();
    expect(matchRequests.at(-1)).toBe('limit=20&hide_done=false&sort=date_desc');
  });

  it('a day picked after the other box\'s day moves that box along, so the range is never backwards (#80)', async () => {
    signIn();
    const matchRequests = fakeBackend();
    render(<UserProvider><Home /></UserProvider>);
    await screen.findByText('Cedar');
    fireEvent.change(screen.getByLabelText('To'), { target: { value: '2026-12-06' } });
    await waitFor(() => expect(matchRequests).toHaveLength(2));
    expect(screen.getByLabelText('From')).toHaveAttribute('max', '2026-12-06');

    fireEvent.change(screen.getByLabelText('From'), { target: { value: '2026-12-09' } });

    expect(screen.getByLabelText('To')).toHaveValue('2026-12-09');
    await waitFor(() => expect(matchRequests).toHaveLength(3));
    expect(matchRequests.at(-1)).toBe(
      'limit=20&hide_done=false&sort=date_desc&date_from=2026-12-09T05%3A00%3A00.000Z&date_to=2026-12-10T05%3A00%3A00.000Z',
    );

    fireEvent.change(screen.getByLabelText('To'), { target: { value: '2026-12-01' } });
    expect(screen.getByLabelText('From')).toHaveValue('2026-12-01');
    // Both boxes changed in one go: one request, and the test waits for it so it can't reach the
    // next test's handlers.
    await waitFor(() => expect(matchRequests).toHaveLength(4));
    expect(matchRequests.at(-1)).toBe(
      'limit=20&hide_done=false&sort=date_desc&date_from=2026-12-01T05%3A00%3A00.000Z&date_to=2026-12-02T05%3A00%3A00.000Z',
    );
    await screen.findByText('No matches.');
  });

  it('a year still being typed (0002) sends nothing (#80)', async () => {
    signIn();
    const matchRequests = fakeBackend();
    render(<UserProvider><Home /></UserProvider>);
    await screen.findByText('Cedar');

    fireEvent.change(screen.getByLabelText('From'), { target: { value: '0002-12-06' } });
    await delay(50);
    expect(matchRequests).toHaveLength(1);

    fireEvent.change(screen.getByLabelText('From'), { target: { value: '2026-12-06' } });
    await waitFor(() => expect(matchRequests).toHaveLength(2));
  });

  it('Load More keeps the dates, and the count line follows what is loaded (#80)', async () => {
    signIn();
    const matchRequests = pagedBackend(25);
    render(<UserProvider><Home /></UserProvider>);
    expect(await screen.findByText('Showing 20 of 25 matches')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText('From'), { target: { value: '2026-12-06' } });
    await waitFor(() => expect(matchRequests.at(-1)).toContain('date_from='));
    await screen.findByText('Showing 20 of 25 matches');

    await userEvent.click(await screen.findByRole('button', { name: 'Load More' }));

    expect(await screen.findByText('Showing 25 of 25 matches')).toBeInTheDocument();
    expect(matchRequests.at(-1)).toBe(
      'limit=20&hide_done=false&sort=date_desc&date_from=2026-12-06T05%3A00%3A00.000Z&before_utc_date=2026-12-06T15%3A06%3A00Z&before_match_id=120',
    );
    // Load More doesn't count again: the total is the first page's.
    expect(countRequests.filter((q) => q.includes('date_from='))).toHaveLength(1);
  });

  it('with "Hide Completed" on, ticking a match lowers the count at once (#80)', async () => {
    signIn();
    fakeBackend();
    render(<UserProvider><Home /></UserProvider>);
    expect(await screen.findByText('Showing 3 of 3 matches')).toBeInTheDocument();
    await userEvent.click(screen.getByLabelText('Hide Completed'));
    expect(await screen.findByText('Showing 2 of 2 matches')).toBeInTheDocument();

    await userEvent.click(screen.getByLabelText('Mark Cedar vs Eastfield as done'));

    expect(screen.getByText('Showing 1 of 1 match')).toBeInTheDocument();
  });

  it("a late count for the previous search doesn't replace the current one (#80)", async () => {
    signIn();
    fakeBackend();
    render(<UserProvider><Home /></UserProvider>);
    await screen.findByText('Showing 3 of 3 matches');
    let release!: () => void;
    const held = new Promise<void>((resolve) => (release = resolve));
    server.use(http.get(`${API}/matches/count`, async ({ request }) => {
      const search = new URL(request.url).searchParams.get('search');
      if (search === 'bir') {
        await held;
        return HttpResponse.json({ count: 99 });
      }
      return HttpResponse.json({ count: search === 'cedar' ? 1 : 3 });
    }));

    const box = screen.getByLabelText('Search teams');
    await userEvent.type(box, 'bir');
    await screen.findByText('Birch');
    await userEvent.clear(box);
    await userEvent.type(box, 'cedar');
    expect(await screen.findByText('Showing 1 of 1 match')).toBeInTheDocument();

    release();
    await delay(50);
    expect(screen.getByText('Showing 1 of 1 match')).toBeInTheDocument();
    expect(screen.queryByText(/of 99/)).not.toBeInTheDocument();
  });

  // Refresh Data reloads page 1 without emptying the list first (a filter change empties it), so
  // the old list is still on screen if the new count answers before the new page.
  it("after Refresh Data, the old list's length isn't shown over the new total while page 1 reloads (#80)", async () => {
    signIn();
    fakeBackend();
    server.use(
      http.get(`${API}/api/matches/sync/status`, () =>
        HttpResponse.json({ last_run_at: '2026-12-11T08:00:00Z', is_fresh: false, status: 'SUCCESS' }),
      ),
      http.post(`${API}/api/matches/sync`, () =>
        HttpResponse.json({ success: true, message: 'Database synced successfully' }),
      ),
    );
    vi.spyOn(window, 'alert').mockImplementation(() => {});
    render(<UserProvider><Home /></UserProvider>);
    await screen.findByText('Showing 3 of 3 matches');
    // The sync found a fourth match: the count says so at once, the list is held.
    const added = makeMatch({ external_id: 4, home_team: { external_id: 14, name: 'Dune United', short_name: 'Dune', tla: 'DUN' } });
    let release!: () => void;
    const held = new Promise<void>((resolve) => (release = resolve));
    let countAnswered = false;
    server.use(
      http.get(`${API}/matches`, async () => {
        await held;
        return HttpResponse.json([...MATCHES, added]);
      }),
      http.get(`${API}/matches/count`, () => {
        countAnswered = true;
        return HttpResponse.json({ count: 4 });
      }),
    );

    await userEvent.click(await screen.findByRole('button', { name: 'Refresh Data' }));
    await waitFor(() => expect(countAnswered).toBe(true));
    await delay(50);
    // The old three are still listed; "Showing 3 of 4" would be wrong.
    expect(screen.getByText('Cedar')).toBeInTheDocument();
    expect(screen.queryByText(/^Showing/)).not.toBeInTheDocument();

    release();
    expect(await screen.findByText('Showing 4 of 4 matches')).toBeInTheDocument();
  });

  it('a failed count leaves the line out, and the list still loads (#80)', async () => {
    signIn();
    fakeBackend();
    server.use(http.get(`${API}/matches/count`, () => HttpResponse.json({ detail: 'Not Found' }, { status: 404 })));
    render(<UserProvider><Home /></UserProvider>);

    expect(await screen.findByText('Cedar')).toBeInTheDocument();
    await delay(50);
    expect(screen.queryByText(/^Showing/)).not.toBeInTheDocument();
    expect(localStorage.getItem('soccer_access_token')).toBe(TOKEN);
  });

  it('signing out clears the dates for the next sign-in (#80)', async () => {
    signIn();
    const matchRequests = fakeBackend();
    render(<UserProvider><Home /></UserProvider>);
    await screen.findByText('Cedar');
    fireEvent.change(screen.getByLabelText('From'), { target: { value: '2026-12-01' } });
    await waitFor(() => expect(matchRequests.at(-1)).toContain('date_from='));

    await openAccountMenu();
    await userEvent.click(screen.getByRole('button', { name: 'Sign Out' }));
    await screen.findByText('Login or create an account to view your matches.');
    act(() => {
      localStorage.setItem('soccer_access_token', TOKEN);
      window.dispatchEvent(new StorageEvent('storage', { key: 'soccer_access_token' }));
    });

    expect(await screen.findByText('Alder')).toBeInTheDocument();
    expect(screen.getByLabelText('From')).toHaveValue('');
    expect(matchRequests.at(-1)).toBe('limit=20&hide_done=false&sort=date_desc');
  });

  it('signs out when deleting the account returns 401', async () => {
    signIn();
    fakeBackend();
    server.use(
      http.delete(`${API}/users/me`, () =>
        HttpResponse.json({ detail: 'Could not validate credentials' }, { status: 401 }),
      ),
    );
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    render(<UserProvider><Home /></UserProvider>);

    await openAccountMenu();
    await userEvent.click(await screen.findByRole('button', { name: 'Delete Account' }));

    expect(await screen.findByText('Login or create an account to view your matches.')).toBeInTheDocument();
    expect(localStorage.getItem('soccer_access_token')).toBeNull();
  });
});

// `count` matches, Team 1 newest, and a GET /matches that pages them as the backend does
// (newest first or, with sort=date_asc, oldest first; hide_done honoured on the server).
// Returns the GET /matches query strings.
function pagedBackend(count: number) {
  const matches = Array.from({ length: count }, (_, i) =>
    makeMatch({
      external_id: 100 + i + 1,
      // One minute apart, newest first: Team 1 kicks off last.
      utc_date: new Date(Date.UTC(2026, 11, 6, 15, count - i)).toISOString().replace('.000Z', 'Z'), // as the API sends it (#80)
      home_team: { external_id: 500 + i, name: `Team ${i + 1}`, short_name: `Team ${i + 1}`, tla: 'TMX' },
    }),
  );
  const done = new Set<number>();
  const matchRequests: string[] = [];
  countRequests = [];
  server.use(
    http.get(`${API}/matches/count`, ({ request }) => {
      const query = new URL(request.url).searchParams;
      countRequests.push(query.toString());
      const rows = filterRows(matches.map((m) => ({ ...m, is_done: done.has(m.external_id) })), query);
      return HttpResponse.json({ count: rows.length });
    }),
    http.get(`${API}/matches`, ({ request }) => {
      const query = new URL(request.url).searchParams;
      matchRequests.push(query.toString());
      const limit = Number(query.get('limit') ?? 20);
      let rows = filterRows(matches.map((m) => ({ ...m, is_done: done.has(m.external_id) })), query);
      const beforeDate = query.get('before_utc_date');
      const beforeId = Number(query.get('before_match_id'));
      if (beforeDate !== null) {
        rows = rows.filter((m) => m.utc_date < beforeDate || (m.utc_date === beforeDate && m.external_id < beforeId));
      }
      if (query.get('sort') === 'date_asc') {
        rows = rows.reverse();
        const afterDate = query.get('after_utc_date');
        const afterId = Number(query.get('after_match_id'));
        if (afterDate !== null) {
          rows = rows.filter((m) => m.utc_date > afterDate || (m.utc_date === afterDate && m.external_id > afterId));
        }
      }
      return HttpResponse.json(rows.slice(0, limit));
    }),
    http.post(`${API}/matches/:id/status`, ({ params, request }) => {
      const id = Number(params.id);
      if (new URL(request.url).searchParams.get('is_done') === 'true') done.add(id);
      else done.delete(id);
      return HttpResponse.json({ message: 'ok' });
    }),
    http.get(`${API}/api/matches/sync/status`, () =>
      HttpResponse.json({ last_run_at: '2026-12-11T08:00:00Z', is_fresh: true, status: 'SUCCESS' }),
    ),
    http.get(`${API}/competitions`, () => HttpResponse.json(COMPETITIONS)),
  );
  return matchRequests;
}
