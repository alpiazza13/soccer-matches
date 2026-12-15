import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse, delay } from 'msw';
import { describe, expect, it, vi } from 'vitest';
import MatchCard from '../components/MatchCard';
import { UserProvider } from '../context/UserContext';
import { API, makeMatch, server, signIn } from './server';
import { HideScoresSwitch, TokenProbe } from './helpers';

function renderCard(onToggle = vi.fn()) {
  signIn();
  render(
    <UserProvider>
      <TokenProbe />
      <MatchCard match={makeMatch({ external_id: 1001, is_done: false })} onToggle={onToggle} />
    </UserProvider>,
  );
  return onToggle;
}

describe('MatchCard', () => {
  it("shows the competition's full name, with no tooltip", async () => {
    renderCard();
    await waitFor(() => expect(screen.getByTestId('token')).toHaveTextContent('test-token'));

    expect(screen.getByText('Example League')).not.toHaveAttribute('title');
    expect(screen.queryByText('EXL')).not.toBeInTheDocument();
  });

  // The tests run in New York (vitest.config.mts). The API sends utc_date with Z (#80); before,
  // it had none, and the card showed 15:00 UTC as 3:00 PM local.
  it('shows the kick-off in local time: 15:00Z on 6 Dec is 10:00 AM, and 01:00Z on 7 Dec is 6 Dec, in New York', () => {
    render(
      <UserProvider>
        <MatchCard match={makeMatch({ external_id: 1, utc_date: '2026-12-06T15:00:00Z' })} onToggle={vi.fn()} />
        <MatchCard match={makeMatch({ external_id: 2, utc_date: '2026-12-07T01:00:00Z' })} onToggle={vi.fn()} />
      </UserProvider>,
    );

    expect(screen.getByText(/12\/6\/2026.*10:00\sAM/)).toBeInTheDocument();
    expect(screen.getByText(/12\/6\/2026.*8:00\sPM/)).toBeInTheDocument();
  });

  it('ticks the box before the server answers, and posts the new status by external_id', async () => {
    let requested: URL | undefined;
    let respond!: () => void;
    const answered = new Promise<void>((resolve) => (respond = resolve));
    server.use(
      http.post(`${API}/matches/:id/status`, async ({ request }) => {
        requested = new URL(request.url);
        await answered; // hold the response until the test has looked at the box
        return HttpResponse.json({ message: 'ok' });
      }),
    );
    const onToggle = renderCard();
    await waitFor(() => expect(screen.getByTestId('token')).toHaveTextContent('test-token'));

    const box = screen.getByLabelText('Mark Northbridge vs Eastfield as done');
    await userEvent.click(box);

    expect(box).toBeChecked(); // optimistic: the request is still pending
    expect(onToggle).toHaveBeenCalledWith(1001, true);
    await waitFor(() => expect(requested).toBeDefined());
    expect(requested!.pathname).toBe('/matches/1001/status');
    expect(requested!.searchParams.get('is_done')).toBe('true');

    respond();
    await delay(10);
    expect(box).toBeChecked();
    expect(onToggle).toHaveBeenCalledTimes(1);
  });

  it('reverts the box and the parent list when the server answers 500', async () => {
    server.use(
      http.post(`${API}/matches/:id/status`, () => HttpResponse.json({ detail: 'boom' }, { status: 500 })),
    );
    vi.spyOn(console, 'error').mockImplementation(() => {});
    const onToggle = renderCard();
    await waitFor(() => expect(screen.getByTestId('token')).toHaveTextContent('test-token'));

    const box = screen.getByLabelText('Mark Northbridge vs Eastfield as done');
    await userEvent.click(box);

    await waitFor(() => expect(box).not.toBeChecked());
    expect(onToggle.mock.calls).toEqual([[1001, true], [1001, false]]);
    expect(screen.getByTestId('token')).toHaveTextContent('test-token'); // a 500 doesn't sign out
  });

  it('reverts and signs out when the server answers 401', async () => {
    server.use(
      http.post(`${API}/matches/:id/status`, () =>
        HttpResponse.json({ detail: 'Could not validate credentials' }, { status: 401 }),
      ),
    );
    vi.spyOn(console, 'error').mockImplementation(() => {});
    const onToggle = renderCard();
    await waitFor(() => expect(screen.getByTestId('token')).toHaveTextContent('test-token'));

    await userEvent.click(screen.getByLabelText('Mark Northbridge vs Eastfield as done'));

    await waitFor(() => expect(screen.getByTestId('token')).toHaveTextContent('none'));
    expect(onToggle.mock.calls).toEqual([[1001, true], [1001, false]]);
    expect(localStorage.getItem('soccer_access_token')).toBeNull();
  });
});

describe('MatchCard with "Hide Scores"', () => {
  it('re-hides a score revealed on the card when "Hide Scores" is turned back on', async () => {
    signIn({ hide_scores: true });
    server.use(http.put(`${API}/users/settings`, () => HttpResponse.json({ message: 'ok' })));
    render(
      <UserProvider>
        <HideScoresSwitch />
        <MatchCard match={makeMatch()} onToggle={vi.fn()} />
      </UserProvider>,
    );
    const score = await screen.findByText('2 - 1');
    await waitFor(() => expect(score).toHaveClass('blur-md'));

    await userEvent.click(score); // reveal this card's score
    expect(score).not.toHaveClass('blur-md');

    await userEvent.click(screen.getByText('switch hide scores')); // off: every score shows
    expect(score).not.toHaveClass('blur-md');
    await userEvent.click(screen.getByText('switch hide scores')); // on again
    await waitFor(() => expect(score).toHaveClass('blur-md'));
  });
});

describe('MatchCard team names', () => {
  it('shows and labels the full name when the short name is missing', () => {
    const match = makeMatch();
    render(
      <UserProvider>
        <MatchCard
          match={{ ...match, home_team: { ...match.home_team, short_name: null } }}
          onToggle={vi.fn()}
        />
      </UserProvider>,
    );

    expect(screen.getByText('Northbridge FC')).toBeInTheDocument();
    expect(screen.getByLabelText('Mark Northbridge FC vs Eastfield as done')).toBeInTheDocument();
  });
});
