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
    expect(matchRequests).toEqual(['limit=20&offset=0&hide_done=false']);

    await userEvent.click(screen.getByLabelText('Hide Completed'));

    await waitFor(() => expect(screen.queryByText('Birch')).not.toBeInTheDocument());
    expect(screen.getByText('Alder')).toBeInTheDocument();
    expect(screen.getByText('Cedar')).toBeInTheDocument();
    await delay(100); // let any second request arrive before counting
    expect(matchRequests).toEqual(['limit=20&offset=0&hide_done=false', 'limit=20&offset=0&hide_done=true']);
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
});
