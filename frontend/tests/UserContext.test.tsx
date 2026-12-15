import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { delay, http, HttpResponse } from 'msw';
import { describe, expect, it, vi } from 'vitest';
import { UserProvider } from '../context/UserContext';
import { API, server, signIn, TOKEN } from './server';
import { HideScoresSwitch, TokenProbe } from './helpers';

function renderProvider() {
  render(
    <UserProvider>
      <TokenProbe />
    </UserProvider>,
  );
}

describe('UserContext', () => {
  it('keeps a saved token that /users/me accepts, and loads hide_scores and the email', async () => {
    signIn({ hide_scores: true, email: 'fan@example.com' });
    renderProvider();
    expect(screen.getByTestId('email')).toHaveTextContent('none'); // profile still loading

    await waitFor(() => expect(screen.getByTestId('loading')).toHaveTextContent('false'));
    expect(screen.getByTestId('token')).toHaveTextContent(TOKEN);
    expect(screen.getByTestId('hide-scores')).toHaveTextContent('true');
    expect(screen.getByTestId('email')).toHaveTextContent('fan@example.com');
  });

  it('keeps the email when Hide Scores is switched, and drops it on sign-out (#73)', async () => {
    signIn({ email: 'fan@example.com' });
    server.use(http.put(`${API}/users/settings`, () => HttpResponse.json({ id: 1, email: 'fan@example.com', hide_scores: true })));
    render(
      <UserProvider>
        <TokenProbe />
        <HideScoresSwitch />
      </UserProvider>,
    );
    await waitFor(() => expect(screen.getByTestId('email')).toHaveTextContent('fan@example.com'));

    await userEvent.click(screen.getByText('switch hide scores'));
    expect(screen.getByTestId('hide-scores')).toHaveTextContent('true');
    expect(screen.getByTestId('email')).toHaveTextContent('fan@example.com');

    act(() => {
      localStorage.removeItem('soccer_access_token');
      window.dispatchEvent(new StorageEvent('storage', { key: 'soccer_access_token' }));
    });
    expect(screen.getByTestId('email')).toHaveTextContent('none');
  });

  it('signs out when /users/me answers 401 for the saved token', async () => {
    localStorage.setItem('soccer_access_token', 'expired-token');
    server.use(
      http.get(`${API}/users/me`, () =>
        HttpResponse.json({ detail: 'Could not validate credentials' }, { status: 401 }),
      ),
    );
    renderProvider();

    await waitFor(() => expect(screen.getByTestId('loading')).toHaveTextContent('false'));
    expect(screen.getByTestId('token')).toHaveTextContent('none');
    expect(localStorage.getItem('soccer_access_token')).toBeNull();
  });

  it('makes no request without a saved token', async () => {
    renderProvider(); // no handlers: any request would fail the test
    await waitFor(() => expect(screen.getByTestId('loading')).toHaveTextContent('false'));
    expect(screen.getByTestId('token')).toHaveTextContent('none');
  });

  it('signs out when another tab signs out', async () => {
    signIn();
    renderProvider();
    await waitFor(() => expect(screen.getByTestId('loading')).toHaveTextContent('false'));

    // What the browser does in this tab when another one removes the token.
    act(() => {
      localStorage.removeItem('soccer_access_token');
      window.dispatchEvent(new StorageEvent('storage', { key: 'soccer_access_token' }));
    });

    expect(screen.getByTestId('token')).toHaveTextContent('none');
  });

  it('a Hide Scores click before the profile loads shows no email until /users/me answers', async () => {
    let answer!: () => void;
    const answered = new Promise<void>((resolve) => (answer = resolve));
    localStorage.setItem('soccer_access_token', TOKEN);
    server.use(
      http.get(`${API}/users/me`, async () => {
        await answered;
        return HttpResponse.json({ id: 1, email: 'fan@example.com', hide_scores: false });
      }),
      http.put(`${API}/users/settings`, () => HttpResponse.json({ id: 1, email: 'fan@example.com', hide_scores: true })),
    );
    render(
      <UserProvider>
        <TokenProbe />
        <HideScoresSwitch />
      </UserProvider>,
    );

    await userEvent.click(screen.getByText('switch hide scores'));
    expect(screen.getByTestId('email')).toHaveTextContent('none');

    answer();
    await waitFor(() => expect(screen.getByTestId('email')).toHaveTextContent('fan@example.com'));
  });

  it("doesn't count one user's settings as another's", async () => {
    signIn({ hide_scores: true });
    renderProvider();
    await waitFor(() => expect(screen.getByTestId('hide-scores')).toHaveTextContent('true'));

    // Another tab signs in as someone else; their profile hasn't loaded yet.
    let answer!: () => void;
    const answered = new Promise<void>((resolve) => (answer = resolve));
    server.use(
      http.get(`${API}/users/me`, async () => {
        await answered;
        return HttpResponse.json({ id: 2, email: 'other@example.com', hide_scores: false });
      }),
    );
    act(() => {
      localStorage.setItem('soccer_access_token', 'other-token');
      window.dispatchEvent(new StorageEvent('storage', { key: 'soccer_access_token' }));
    });

    expect(screen.getByTestId('token')).toHaveTextContent('other-token');
    expect(screen.getByTestId('loading')).toHaveTextContent('true');
    expect(screen.getByTestId('hide-scores')).toHaveTextContent('false');
    expect(screen.getByTestId('email')).toHaveTextContent('none'); // not the previous user's

    answer();
    await waitFor(() => expect(screen.getByTestId('loading')).toHaveTextContent('false'));
    expect(screen.getByTestId('hide-scores')).toHaveTextContent('false');
    expect(screen.getByTestId('email')).toHaveTextContent('other@example.com');
  });

  it("a failed save for the previous token doesn't touch the next user's settings or sign them out", async () => {
    signIn({ hide_scores: false });
    let failSave!: () => void;
    const saveFails = new Promise<void>((resolve) => (failSave = resolve));
    server.use(
      http.put(`${API}/users/settings`, async () => {
        await saveFails;
        return HttpResponse.json({ detail: 'Could not validate credentials' }, { status: 401 });
      }),
    );
    vi.spyOn(console, 'error').mockImplementation(() => {});
    render(
      <UserProvider>
        <TokenProbe />
        <HideScoresSwitch />
      </UserProvider>,
    );
    await waitFor(() => expect(screen.getByTestId('loading')).toHaveTextContent('false'));
    await userEvent.click(screen.getByText('switch hide scores')); // PUT held

    // Meanwhile another tab signs in as someone else, and their profile loads.
    server.use(
      http.get(`${API}/users/me`, () => HttpResponse.json({ id: 2, email: 'other@example.com', hide_scores: true })),
    );
    act(() => {
      localStorage.setItem('soccer_access_token', 'other-token');
      window.dispatchEvent(new StorageEvent('storage', { key: 'soccer_access_token' }));
    });
    await waitFor(() => expect(screen.getByTestId('loading')).toHaveTextContent('false'));

    failSave(); // the first user's PUT now fails with a 401
    await delay(20);

    expect(screen.getByTestId('token')).toHaveTextContent('other-token');
    expect(screen.getByTestId('loading')).toHaveTextContent('false');
    expect(screen.getByTestId('hide-scores')).toHaveTextContent('true');
    expect(screen.getByTestId('email')).toHaveTextContent('other@example.com');
  });
});

