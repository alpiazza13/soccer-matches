import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import AccountMenu from '../components/AccountMenu';
import { UserProvider } from '../context/UserContext';
import { TokenProbe } from './helpers';
import { http, HttpResponse } from 'msw';
import { API, ICON_URL, server, signIn } from './server';

// jsdom can't load pictures, so the cropper is a stand-in (see IconControls.test.tsx).
vi.mock('react-easy-crop', () => ({
  default: () => <div data-testid="cropper" />,
}));

beforeEach(() => {
  URL.createObjectURL = vi.fn(() => 'blob:picked-picture');
  URL.revokeObjectURL = vi.fn();
});
afterEach(() => {
  document.head.querySelectorAll('link[rel="icon"]').forEach((link) => link.remove());
});

function renderMenu(onDeleteAccount = vi.fn()) {
  render(
    <UserProvider>
      <p>Outside the menu</p>
      <AccountMenu onDeleteAccount={onDeleteAccount} />
      <TokenProbe />
    </UserProvider>,
  );
  return onDeleteAccount;
}

const menuButton = () => screen.findByRole('button', { name: 'Account menu' });

describe('account menu', () => {
  it('opens to show who is signed in and the account actions, and closes again', async () => {
    const user = userEvent.setup();
    signIn({ email: 'fan@example.com' });
    renderMenu();

    const button = await menuButton();
    await waitFor(() => expect(button).toHaveTextContent('F'));
    expect(button).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByRole('button', { name: 'Sign Out' })).not.toBeInTheDocument();

    await user.click(button);
    expect(button).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByText('Signed in as')).toBeVisible();
    expect(screen.getByText('fan@example.com', { selector: 'p' })).toBeVisible(); // TokenProbe shows it too
    for (const name of ['Add Icon', 'Delete Account', 'Sign Out']) {
      expect(screen.getByRole('button', { name })).toBeVisible();
    }
    expect(screen.queryByRole('button', { name: 'Reset Icon' })).not.toBeInTheDocument();

    await user.click(button);
    expect(button).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByRole('button', { name: 'Sign Out' })).not.toBeInTheDocument();
  });

  it("shows the email's first letter on its button even with an icon, and Change Icon and Reset Icon inside", async () => {
    const user = userEvent.setup();
    signIn({ email: 'fan@example.com', icon: ICON_URL });
    renderMenu();

    const button = await menuButton();
    await user.click(button);
    expect(await screen.findByRole('button', { name: 'Reset Icon' })).toBeVisible();
    expect(screen.getByRole('button', { name: 'Change Icon' })).toBeVisible();
    expect(button).toHaveTextContent('F');
    expect(button.querySelector('img')).toBeNull();
  });

  it('closes on a click outside it, and on Escape with focus back on its button', async () => {
    const user = userEvent.setup();
    signIn();
    renderMenu();

    const button = await menuButton();
    await user.click(button);
    await user.click(screen.getByText('Outside the menu'));
    expect(button).toHaveAttribute('aria-expanded', 'false');

    await user.click(button);
    await user.tab(); // into the menu
    await user.keyboard('{Escape}');
    expect(button).toHaveAttribute('aria-expanded', 'false');
    expect(button).toHaveFocus();
  });

  it('Sign Out signs out', async () => {
    const user = userEvent.setup();
    signIn();
    renderMenu();

    await user.click(await menuButton());
    await user.click(screen.getByRole('button', { name: 'Sign Out' }));
    await waitFor(() => expect(screen.getByTestId('token')).toHaveTextContent('none'));
  });

  it('Delete Account closes the menu and hands over to the page', async () => {
    const user = userEvent.setup();
    signIn();
    const onDeleteAccount = renderMenu();

    const button = await menuButton();
    await user.click(button);
    await user.click(screen.getByRole('button', { name: 'Delete Account' }));
    // After the menu has closed, so the page's confirm() isn't drawn over an open menu.
    await waitFor(() => expect(onDeleteAccount).toHaveBeenCalledOnce());
    expect(button).toHaveAttribute('aria-expanded', 'false');
  });

  it('Add Icon closes the menu, and the cropper still opens over the page', async () => {
    const user = userEvent.setup();
    signIn();
    renderMenu();

    const button = await menuButton();
    await user.click(button);
    await user.click(screen.getByRole('button', { name: 'Add Icon' }));
    expect(button).toHaveAttribute('aria-expanded', 'false');
    await user.upload(screen.getByLabelText('Icon picture'), new File(['x'], 'me.png', { type: 'image/png' }));

    // The menu's panel is hidden now; the cropper is drawn outside it, so it shows anyway.
    expect(await screen.findByRole('dialog', { name: 'Choose your icon' })).toBeVisible();
  });

  it('after Reset Icon, focus moves to Add Icon, and a failed reset is forgotten when the menu reopens', async () => {
    const user = userEvent.setup();
    signIn({ icon: ICON_URL });
    let fail = true;
    server.use(
      http.delete(`${API}/users/me/icon`, () =>
        fail
          ? HttpResponse.json({ detail: 'Database unavailable' }, { status: 503 })
          : HttpResponse.json({ id: 1, email: 'fan@example.com', hide_scores: false, has_custom_icon: false }),
      ),
    );
    renderMenu();

    const button = await menuButton();
    await user.click(button);
    await user.click(await screen.findByRole('button', { name: 'Reset Icon' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Database unavailable');

    await user.click(button); // close
    await user.click(button); // reopen
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();

    fail = false;
    await user.click(screen.getByRole('button', { name: 'Reset Icon' }));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Add Icon' })).toHaveFocus());
    expect(button).toHaveAttribute('aria-expanded', 'true');
  });
});
