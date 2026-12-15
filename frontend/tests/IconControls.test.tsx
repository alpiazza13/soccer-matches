import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import IconControls from '../components/IconControls';
import TabIcon from '../components/TabIcon';
import { NO_ICON } from '../lib/noIcon';
import { UserProvider, useUser } from '../context/UserContext';
import { TokenProbe } from './helpers';
import { API, ICON_URL, server, signIn, TOKEN } from './server';

// jsdom can't load pictures or draw on a canvas, so the cropper and the drawing are stand-ins:
// the cropper reports a fixed area at once (as react-easy-crop does when the picture loads) and
// shows which shape it was given; cropToPng returns a data URL naming the shape it drew.
vi.mock('react-easy-crop', () => ({
  default: ({ cropShape, onCropComplete }: {
    cropShape: string;
    onCropComplete: (area: unknown, pixels: unknown) => void;
  }) => {
    queueMicrotask(() => onCropComplete({}, { x: 10, y: 20, width: 300, height: 300 }));
    return <div data-testid="cropper" data-shape={cropShape} />;
  },
}));
const cropToPng = vi.fn(async (_src: string, _area: unknown, shape: string) => `data:image/png;base64,${shape}`);
vi.mock('../lib/iconImage', () => ({ cropToPng: (...args: [string, unknown, string]) => cropToPng(...args) }));

beforeEach(() => {
  // jsdom has no object URLs.
  URL.createObjectURL = vi.fn(() => 'blob:picked-picture');
  URL.revokeObjectURL = vi.fn();
});
afterEach(() => {
  cropToPng.mockClear();
  document.head.querySelectorAll('link[rel="icon"]').forEach((link) => link.remove());
});

function IconProbe() {
  const { iconUrl } = useUser();
  return <div data-testid="icon">{iconUrl ?? 'none'}</div>;
}

function renderControls() {
  return render(
    <UserProvider>
      <TabIcon />
      <IconControls />
      <IconProbe />
      <TokenProbe />
    </UserProvider>,
  );
}

const tabIcon = () => document.head.querySelector<HTMLLinkElement>('link[rel="icon"]');
// The link's href as written (not resolved against the page's address).
const tabIconHref = () => tabIcon()?.getAttribute('href');

async function pickPicture(user: ReturnType<typeof userEvent.setup>) {
  // "Add Icon" without an icon, "Change Icon" with one.
  await user.click(await screen.findByRole('button', { name: /^(Add|Change) Icon$/ }));
  const file = new File(['not really a picture'], 'crest.jpg', { type: 'image/jpeg' });
  await user.upload(screen.getByLabelText('Icon picture'), file);
  return screen.findByRole('dialog', { name: 'Choose your icon' });
}

describe('tab icon', () => {
  it("puts the user's icon on the tab, and points it at the missing default on sign-out", async () => {
    signIn({ icon: ICON_URL });
    renderControls();

    await waitFor(() => expect(tabIcon()).toHaveAttribute('href', ICON_URL));

    // Signing out in another tab: the same store change a sign-out here makes.
    localStorage.removeItem('soccer_access_token');
    window.dispatchEvent(new StorageEvent('storage'));
    await waitFor(() => expect(screen.getByTestId('token')).toHaveTextContent('none'));
    // Not removed: a browser would keep showing a removed icon until the next page load. A 404
    // makes it show its generic icon instead.
    expect(tabIconHref()).toBe(NO_ICON);
    expect(document.head.querySelectorAll('link[rel="icon"]')).toHaveLength(1);
  });

  it("adds the user's icon after the layout's own link, so the browser uses it", async () => {
    // What the root layout's metadata.icons puts in every page's HTML.
    const layoutLink = document.createElement('link');
    layoutLink.rel = 'icon';
    layoutLink.setAttribute('href', NO_ICON);
    document.head.appendChild(layoutLink);
    signIn({ icon: ICON_URL });
    renderControls();

    const links = () => [...document.head.querySelectorAll<HTMLLinkElement>('link[rel="icon"]')];
    await waitFor(() => expect(links().at(-1)).toHaveAttribute('href', ICON_URL));
    expect(links()).toHaveLength(2);
    expect(links()[0]).toBe(layoutLink);

    localStorage.removeItem('soccer_access_token');
    window.dispatchEvent(new StorageEvent('storage'));
    await waitFor(() => expect(links().at(-1)).toHaveAttribute('href', NO_ICON));
    expect(layoutLink).toHaveAttribute('href', NO_ICON);
  });

  it('leaves the tab without an icon, and never asks for one, when the user has none', async () => {
    let asked = false;
    signIn();
    server.use(
      http.get(`${API}/users/me/icon`, () => {
        asked = true;
        return HttpResponse.json({ detail: 'No icon uploaded' }, { status: 404 });
      }),
    );
    renderControls();

    await screen.findByRole('button', { name: 'Add Icon' });
    await waitFor(() => expect(screen.getByTestId('loading')).toHaveTextContent('false'));
    expect(tabIcon()).toBeNull();
    expect(asked).toBe(false);
  });

  it('treats a profile without has_custom_icon (an older backend) as no icon', async () => {
    localStorage.setItem('soccer_access_token', TOKEN);
    server.use(
      http.get(`${API}/users/me`, () =>
        HttpResponse.json({ id: 1, email: 'fan@example.com', hide_scores: false }),
      ),
    );
    renderControls();

    await waitFor(() => expect(screen.getByTestId('email')).toHaveTextContent('fan@example.com'));
    expect(screen.getByTestId('icon')).toHaveTextContent('none');
  });

  it("a failed icon request leaves no icon and doesn't sign out", async () => {
    signIn({ icon: ICON_URL });
    server.use(http.get(`${API}/users/me/icon`, () => HttpResponse.error()));
    vi.spyOn(console, 'error').mockImplementation(() => {});
    renderControls();

    await waitFor(() => expect(console.error).toHaveBeenCalled());
    expect(screen.getByTestId('token')).toHaveTextContent(TOKEN);
    expect(screen.getByTestId('icon')).toHaveTextContent('none');
    vi.mocked(console.error).mockRestore();
  });
});

describe('changing the icon', () => {
  it('crops a circle by default, uploads it, and shows it on the tab', async () => {
    const user = userEvent.setup();
    let uploaded: unknown;
    signIn();
    server.use(
      http.put(`${API}/users/me/icon`, async ({ request }) => {
        expect(request.headers.get('Authorization')).toBe(`Bearer ${TOKEN}`);
        uploaded = await request.json();
        return HttpResponse.json({ id: 1, email: 'fan@example.com', hide_scores: false, has_custom_icon: true });
      }),
    );
    renderControls();

    expect(await screen.findByRole('button', { name: 'Add Icon' })).toBeInTheDocument();
    await pickPicture(user);
    expect(screen.getByTestId('cropper')).toHaveAttribute('data-shape', 'round');
    await user.click(await screen.findByRole('button', { name: 'Save' }));

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(cropToPng).toHaveBeenCalledWith('blob:picked-picture', { x: 10, y: 20, width: 300, height: 300 }, 'circle');
    expect(uploaded).toEqual({ data_url: 'data:image/png;base64,circle' });
    expect(tabIcon()).toHaveAttribute('href', 'data:image/png;base64,circle');
    expect(screen.getByRole('button', { name: 'Reset Icon' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Change Icon' })).toBeInTheDocument();
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:picked-picture');
  });

  it('crops a square when "Square" is chosen', async () => {
    const user = userEvent.setup();
    signIn();
    server.use(
      http.put(`${API}/users/me/icon`, () =>
        HttpResponse.json({ id: 1, email: 'fan@example.com', hide_scores: false, has_custom_icon: true }),
      ),
    );
    renderControls();

    await pickPicture(user);
    await user.click(screen.getByRole('radio', { name: 'Square' }));
    expect(screen.getByTestId('cropper')).toHaveAttribute('data-shape', 'rect');
    await user.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(tabIcon()).toHaveAttribute('href', 'data:image/png;base64,square'));
  });

  it('a new upload replaces the icon already shown', async () => {
    const user = userEvent.setup();
    signIn({ icon: ICON_URL });
    server.use(
      http.put(`${API}/users/me/icon`, () =>
        HttpResponse.json({ id: 1, email: 'fan@example.com', hide_scores: false, has_custom_icon: true }),
      ),
    );
    renderControls();
    await waitFor(() => expect(tabIcon()).toHaveAttribute('href', ICON_URL));

    await pickPicture(user);
    await user.click(await screen.findByRole('button', { name: 'Save' }));

    await waitFor(() => expect(tabIcon()).toHaveAttribute('href', 'data:image/png;base64,circle'));
    expect(document.head.querySelectorAll('link[rel="icon"]')).toHaveLength(1);
  });

  it('focuses Cancel when the cropper opens, so Escape closes it at once', async () => {
    const user = userEvent.setup();
    signIn();
    renderControls();

    await pickPicture(user);
    await waitFor(() => expect(screen.getByRole('button', { name: 'Cancel' })).toHaveFocus());
    await user.keyboard('{Escape}');

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(cropToPng).not.toHaveBeenCalled();
  });

  it('Cancel closes the cropper without uploading', async () => {
    const user = userEvent.setup();
    signIn();
    renderControls(); // no PUT handler: an upload would fail the test

    await pickPicture(user);
    await user.click(screen.getByRole('button', { name: 'Cancel' }));

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(cropToPng).not.toHaveBeenCalled();
    expect(screen.getByTestId('icon')).toHaveTextContent('none');
  });

  it("shows the backend's message and keeps the cropper open when the upload is refused", async () => {
    const user = userEvent.setup();
    signIn();
    server.use(
      http.put(`${API}/users/me/icon`, () =>
        HttpResponse.json({ detail: 'The icon must be at most 100 KB' }, { status: 413 }),
      ),
    );
    renderControls();

    await pickPicture(user);
    await user.click(await screen.findByRole('button', { name: 'Save' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('The icon must be at most 100 KB');
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled();
    expect(tabIcon()).toBeNull();
  });

  it("says so when the picture can't be drawn (e.g. HEIC outside Safari)", async () => {
    const user = userEvent.setup();
    signIn();
    cropToPng.mockRejectedValueOnce(new Error("The picture couldn't be read"));
    vi.spyOn(console, 'error').mockImplementation(() => {});
    renderControls();

    await pickPicture(user);
    await user.click(await screen.findByRole('button', { name: 'Save' }));

    expect(await screen.findByRole('alert')).toHaveTextContent("This picture can't be opened here. Try a PNG or JPEG.");
    vi.mocked(console.error).mockRestore();
  });

  it('a 401 on upload signs out', async () => {
    const user = userEvent.setup();
    signIn();
    server.use(
      http.put(`${API}/users/me/icon`, () =>
        HttpResponse.json({ detail: 'Could not validate credentials' }, { status: 401 }),
      ),
    );
    renderControls();

    await pickPicture(user);
    await user.click(await screen.findByRole('button', { name: 'Save' }));

    await waitFor(() => expect(screen.getByTestId('token')).toHaveTextContent('none'));
  });

  it("a 401 for a token that is no longer current doesn't leave the cropper on \"Saving…\"", async () => {
    const user = userEvent.setup();
    signIn();
    let answer: () => void = () => {};
    server.use(
      http.put(`${API}/users/me/icon`, async () => {
        await new Promise<void>((resolve) => { answer = resolve; });
        return HttpResponse.json({ detail: 'Could not validate credentials' }, { status: 401 });
      }),
    );
    renderControls();

    await pickPicture(user);
    await user.click(await screen.findByRole('button', { name: 'Save' }));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Saving…' })).toBeDisabled());
    // Another tab signs in as someone else before the 401 arrives: nothing signs out here.
    localStorage.setItem('soccer_access_token', 'newer-token');
    answer();

    expect(await screen.findByRole('alert')).toHaveTextContent('Your session has expired. Please sign in again.');
    expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled();
  });
});

describe('resetting the icon', () => {
  it('takes the icon off the tab and hides "Reset Icon"', async () => {
    const user = userEvent.setup();
    let deleted = false;
    signIn({ icon: ICON_URL });
    server.use(
      http.delete(`${API}/users/me/icon`, () => {
        deleted = true;
        return HttpResponse.json({ id: 1, email: 'fan@example.com', hide_scores: false, has_custom_icon: false });
      }),
    );
    renderControls();
    await waitFor(() => expect(tabIcon()).toHaveAttribute('href', ICON_URL));

    await user.click(screen.getByRole('button', { name: 'Reset Icon' }));

    await waitFor(() => expect(tabIconHref()).toBe(NO_ICON));
    expect(deleted).toBe(true);
    expect(screen.queryByRole('button', { name: 'Reset Icon' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Add Icon' })).toBeInTheDocument();
  });

  it('keeps the icon and shows an error when the reset fails', async () => {
    const user = userEvent.setup();
    signIn({ icon: ICON_URL });
    server.use(http.delete(`${API}/users/me/icon`, () => HttpResponse.json({ detail: 'Server error' }, { status: 500 })));
    renderControls();
    await waitFor(() => expect(tabIcon()).toHaveAttribute('href', ICON_URL));

    await user.click(screen.getByRole('button', { name: 'Reset Icon' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Server error');
    expect(tabIcon()).toHaveAttribute('href', ICON_URL);
  });
});
