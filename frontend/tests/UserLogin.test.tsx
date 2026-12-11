import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';
import UserLogin from '../components/UserLogin';
import { UserProvider } from '../context/UserContext';
import { API, server } from './server';
import { TokenProbe } from './TokenProbe';

function renderLogin() {
  render(
    <UserProvider>
      <TokenProbe />
      <UserLogin />
    </UserProvider>,
  );
}

async function fillIn(email: string, password: string) {
  await userEvent.type(screen.getByPlaceholderText('name@example.com'), email);
  await userEvent.type(screen.getByPlaceholderText('Enter your password'), password);
}

describe('UserLogin', () => {
  it('creates the account, then signs in with the same credentials', async () => {
    const calls: string[] = [];
    server.use(
      http.post(`${API}/users`, async ({ request }) => {
        calls.push(`POST /users ${JSON.stringify(await request.json())}`);
        return HttpResponse.json({ id: 7, email: 'new.fan@example.com', hide_scores: false });
      }),
      http.post(`${API}/token`, async ({ request }) => {
        const form = new URLSearchParams(await request.text());
        calls.push(`POST /token ${request.headers.get('Content-Type')} ${form.get('username')} ${form.get('password')}`);
        return HttpResponse.json({ access_token: 'fresh-token', token_type: 'bearer' });
      }),
      // UserContext validates every new token and loads its settings.
      http.get(`${API}/users/me`, ({ request }) => {
        calls.push(`GET /users/me ${request.headers.get('Authorization')}`);
        return HttpResponse.json({ id: 7, email: 'new.fan@example.com', hide_scores: false });
      }),
    );
    renderLogin();

    await fillIn('new.fan@example.com', 'long-enough-password');
    await userEvent.click(screen.getByRole('button', { name: 'Create Account' }));

    await waitFor(() => expect(screen.getByTestId('token')).toHaveTextContent('fresh-token'));
    expect(localStorage.getItem('soccer_access_token')).toBe('fresh-token');
    expect(calls).toEqual([
      'POST /users {"email":"new.fan@example.com","password":"long-enough-password"}',
      'POST /token application/x-www-form-urlencoded new.fan@example.com long-enough-password',
      'GET /users/me Bearer fresh-token',
    ]);
  });

  it("signing in loads the user's Hide Scores setting", async () => {
    server.use(
      http.post(`${API}/token`, () => HttpResponse.json({ access_token: 'fresh-token', token_type: 'bearer' })),
      http.get(`${API}/users/me`, () => HttpResponse.json({ id: 7, email: 'fan@example.com', hide_scores: true })),
    );
    renderLogin();

    await fillIn('fan@example.com', 'long-enough-password');
    await userEvent.click(screen.getByRole('button', { name: 'Sign In' }));

    await waitFor(() => expect(screen.getByTestId('loading')).toHaveTextContent('false'));
    expect(screen.getByTestId('token')).toHaveTextContent('fresh-token');
    expect(screen.getByTestId('hide-scores')).toHaveTextContent('true');
  });

  it("shows the backend's 422 detail and stays signed out", async () => {
    // The backend's own 422 handler (main.py) sends a message string, not FastAPI's default list.
    server.use(
      http.post(`${API}/users`, () =>
        HttpResponse.json({ detail: 'Please enter a valid email address.' }, { status: 422 }),
      ),
    );
    renderLogin();

    await fillIn('not-an-email', 'long-enough-password');
    await userEvent.click(screen.getByRole('button', { name: 'Create Account' }));

    expect(await screen.findByText('Please enter a valid email address.')).toBeInTheDocument();
    expect(screen.getByTestId('token')).toHaveTextContent('none');
    expect(localStorage.getItem('soccer_access_token')).toBeNull();
  });
});
