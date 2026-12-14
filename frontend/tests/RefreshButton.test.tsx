import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it, vi } from 'vitest';
import RefreshButton from '../components/RefreshButton';
import { API, server, TOKEN } from './server';

const minutesAgo = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();

function renderButton(props: { isFresh: boolean; lastStatus: string | null; lastSynced?: string | null }) {
  const onSyncComplete = vi.fn();
  const onUnauthorized = vi.fn();
  render(
    <RefreshButton
      onSyncComplete={onSyncComplete}
      onUnauthorized={onUnauthorized}
      isFresh={props.isFresh}
      lastSynced={props.lastSynced === undefined ? minutesAgo(1) : props.lastSynced}
      lastStatus={props.lastStatus}
      token={TOKEN}
    />,
  );
  return { onSyncComplete, onUnauthorized };
}

const alertSpy = () => vi.spyOn(window, 'alert').mockImplementation(() => {});

describe('RefreshButton: what the button says (#50)', () => {
  it('after a sync that worked, while fresh: "Data Up to Date", not pressable', () => {
    renderButton({ isFresh: true, lastStatus: 'SUCCESS' });
    expect(screen.getByRole('button', { name: 'Data Up to Date' })).toBeDisabled();
    expect(screen.queryByRole('status')).toBeNull();
  });

  it('after a failed sync, while fresh: when it can retry, never "Data Up to Date"', () => {
    renderButton({ isFresh: true, lastStatus: 'FAILED', lastSynced: minutesAgo(1) });
    // 5-minute window, 1 minute gone: 4 minutes left.
    expect(screen.getByRole('button', { name: 'Retry in 4 min' })).toBeDisabled();
    expect(screen.queryByText('Data Up to Date')).toBeNull();
    expect(screen.getByRole('status')).toHaveTextContent('Last sync failed');
  });

  it('after a sync that skipped matches, while fresh: when it can retry', () => {
    renderButton({ isFresh: true, lastStatus: 'PARTIAL', lastSynced: minutesAgo(3.5) });
    expect(screen.getByRole('button', { name: 'Retry in 2 min' })).toBeDisabled(); // 1.5 rounded up
    expect(screen.getByRole('status')).toHaveTextContent('Last sync skipped some matches');
  });

  it('once the window has passed but is_fresh has not caught up yet: "Retry shortly"', () => {
    renderButton({ isFresh: true, lastStatus: 'FAILED', lastSynced: minutesAgo(6) });
    expect(screen.getByRole('button', { name: 'Retry shortly' })).toBeDisabled();
  });

  it('never counts down from more than the 5-minute window (a browser clock behind the server\'s)', () => {
    renderButton({ isFresh: true, lastStatus: 'FAILED', lastSynced: minutesAgo(-60) });
    expect(screen.getByRole('button', { name: 'Retry in 5 min' })).toBeDisabled();
  });

  it('while a sync runs (the background Lambda in production): "Syncing...", not "Data Up to Date"', () => {
    renderButton({ isFresh: true, lastStatus: 'IN_PROGRESS' });
    expect(screen.getByRole('button', { name: 'Syncing...' })).toBeDisabled();
  });

  it('after a failed sync, once not fresh: pressable again, the red line stays', () => {
    renderButton({ isFresh: false, lastStatus: 'FAILED', lastSynced: minutesAgo(10) });
    expect(screen.getByRole('button', { name: 'Refresh Data' })).toBeEnabled();
    expect(screen.getByRole('status')).toHaveTextContent('Last sync failed');
  });
});

describe('RefreshButton: pressing it', () => {
  it('shows the message of a sync that skipped matches, with the bearer token, and reloads', async () => {
    let auth: string | null = null;
    server.use(
      http.post(`${API}/api/matches/sync`, ({ request }) => {
        auth = request.headers.get('Authorization');
        return HttpResponse.json({ success: true, message: 'Database synced, but some matches were skipped.' });
      }),
    );
    const alert = alertSpy();
    const { onSyncComplete } = renderButton({ isFresh: false, lastStatus: 'SUCCESS', lastSynced: minutesAgo(10) });

    await userEvent.click(screen.getByRole('button', { name: 'Refresh Data' }));

    await waitFor(() => expect(alert).toHaveBeenCalledWith('Database synced, but some matches were skipped.'));
    expect(auth).toBe(`Bearer ${TOKEN}`);
    expect(onSyncComplete).toHaveBeenCalledTimes(1);
  });

  it('a failed sync (500) shows its detail and reloads the status, instead of saying nothing', async () => {
    server.use(
      http.post(`${API}/api/matches/sync`, () =>
        HttpResponse.json({ detail: 'Failed to sync with Football API. Check server logs.' }, { status: 500 }),
      ),
    );
    const alert = alertSpy();
    const { onSyncComplete } = renderButton({ isFresh: false, lastStatus: null, lastSynced: null });

    await userEvent.click(screen.getByRole('button', { name: 'Refresh Data' }));

    await waitFor(() => expect(alert).toHaveBeenCalledWith('Failed to sync with Football API. Check server logs.'));
    expect(onSyncComplete).toHaveBeenCalledTimes(1);
  });

  it('an error without the backend\'s JSON body (a gateway\'s HTML page) says "Sync failed"', async () => {
    server.use(
      http.post(`${API}/api/matches/sync`, () =>
        new HttpResponse('<html>Bad Gateway</html>', { status: 502, headers: { 'Content-Type': 'text/html' } }),
      ),
    );
    const alert = alertSpy();
    const { onSyncComplete } = renderButton({ isFresh: false, lastStatus: null, lastSynced: null });

    await userEvent.click(screen.getByRole('button', { name: 'Refresh Data' }));

    await waitFor(() => expect(alert).toHaveBeenCalledWith('Sync failed'));
    expect(onSyncComplete).toHaveBeenCalledTimes(1);
  });

  it('signs out instead of showing an error when the sync request returns 401', async () => {
    server.use(
      http.post(`${API}/api/matches/sync`, () =>
        HttpResponse.json({ detail: 'Could not validate credentials' }, { status: 401 }),
      ),
    );
    const alert = alertSpy();
    const { onSyncComplete, onUnauthorized } = renderButton({
      isFresh: false,
      lastStatus: null,
      lastSynced: null,
    });

    await userEvent.click(screen.getByRole('button', { name: 'Refresh Data' }));

    await waitFor(() => expect(onUnauthorized).toHaveBeenCalledTimes(1));
    expect(onSyncComplete).not.toHaveBeenCalled();
    expect(alert).not.toHaveBeenCalled();
  });
});
