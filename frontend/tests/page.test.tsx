import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { delay, http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';
import Home from '../app/page';
import { UserProvider } from '../context/UserContext';
import { API, makeMatch, server, signIn } from './server';

const MATCHES = [
  makeMatch({ external_id: 1, home_team: { external_id: 11, name: 'Alder Town', short_name: 'Alder', tla: 'ALD' } }),
  makeMatch({ external_id: 2, home_team: { external_id: 12, name: 'Birch Rovers', short_name: 'Birch', tla: 'BIR' }, is_done: true }),
  makeMatch({ external_id: 3, home_team: { external_id: 13, name: 'Cedar City', short_name: 'Cedar', tla: 'CED' } }),
];

// A backend that keeps each match's status and honours hide_done, as GET /matches does.
// Returns the list of GET /matches query strings, in order.
function fakeBackend() {
  const done = new Map(MATCHES.map((m) => [m.external_id, m.is_done]));
  const matchRequests: string[] = [];
  server.use(
    http.get(`${API}/matches`, ({ request }) => {
      const query = new URL(request.url).searchParams;
      matchRequests.push(query.toString());
      const hideDone = query.get('hide_done') === 'true';
      return HttpResponse.json(
        MATCHES.map((m) => ({ ...m, is_done: done.get(m.external_id)! })).filter((m) => !(hideDone && m.is_done)),
      );
    }),
    http.post(`${API}/matches/:id/status`, ({ params, request }) => {
      done.set(Number(params.id), new URL(request.url).searchParams.get('is_done') === 'true');
      return HttpResponse.json({ message: 'ok' });
    }),
    http.get(`${API}/api/matches/sync/status`, () =>
      HttpResponse.json({ last_run_at: '2026-12-11T08:00:00Z', is_fresh: true, status: 'SUCCESS' }),
    ),
  );
  return matchRequests;
}

describe('match list page', () => {
  it('"Hide Completed" asks for hide_done=true once and hides the done match', async () => {
    signIn();
    const matchRequests = fakeBackend();
    render(<UserProvider><Home /></UserProvider>);

    expect(await screen.findByText('Birch')).toBeInTheDocument();
    expect(matchRequests).toEqual(['limit=20&hide_done=false']);

    await userEvent.click(screen.getByLabelText('Hide Completed'));

    await waitFor(() => expect(screen.queryByText('Birch')).not.toBeInTheDocument());
    expect(screen.getByText('Alder')).toBeInTheDocument();
    expect(screen.getByText('Cedar')).toBeInTheDocument();
    await delay(100); // let any second request arrive before counting
    expect(matchRequests).toEqual(['limit=20&hide_done=false', 'limit=20&hide_done=true']);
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
      'limit=20&hide_done=true&before_utc_date=2026-12-06T15%3A06%3A00&before_match_id=120',
    );
  });
});

// `count` matches, Team 1 newest, and a GET /matches that pages them as the backend does
// (newest first, hide_done honoured on the server). Returns the GET /matches query strings.
function pagedBackend(count: number) {
  const matches = Array.from({ length: count }, (_, i) =>
    makeMatch({
      external_id: 100 + i + 1,
      // One minute apart, newest first: Team 1 kicks off last.
      utc_date: new Date(Date.UTC(2026, 11, 6, 15, count - i)).toISOString().replace('.000Z', ''),
      home_team: { external_id: 500 + i, name: `Team ${i + 1}`, short_name: `Team ${i + 1}`, tla: 'TMX' },
    }),
  );
  const done = new Set<number>();
  const matchRequests: string[] = [];
  server.use(
    http.get(`${API}/matches`, ({ request }) => {
      const query = new URL(request.url).searchParams;
      matchRequests.push(query.toString());
      const limit = Number(query.get('limit') ?? 20);
      let rows = matches
        .map((m) => ({ ...m, is_done: done.has(m.external_id) }))
        .filter((m) => !(query.get('hide_done') === 'true' && m.is_done));
      const beforeDate = query.get('before_utc_date');
      const beforeId = Number(query.get('before_match_id'));
      if (beforeDate !== null) {
        rows = rows.filter((m) => m.utc_date < beforeDate || (m.utc_date === beforeDate && m.external_id < beforeId));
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
  );
  return matchRequests;
}
