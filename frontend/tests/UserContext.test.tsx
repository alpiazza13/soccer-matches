import { render, screen, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';
import { UserProvider } from '../context/UserContext';
import { API, server, signIn, TOKEN } from './server';
import { TokenProbe } from './TokenProbe';

function renderProvider() {
  render(
    <UserProvider>
      <TokenProbe />
    </UserProvider>,
  );
}

describe('UserContext', () => {
  it('keeps a saved token that /users/me accepts, and loads hide_scores', async () => {
    signIn({ hide_scores: true });
    renderProvider();

    await waitFor(() => expect(screen.getByTestId('loading')).toHaveTextContent('false'));
    expect(screen.getByTestId('token')).toHaveTextContent(TOKEN);
    expect(screen.getByTestId('hide-scores')).toHaveTextContent('true');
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
});
