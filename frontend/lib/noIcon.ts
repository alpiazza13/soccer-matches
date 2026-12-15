// The tab icon's address when there is no user icon: a path that never existed, so it fails to
// load (a 404, or a page that isn't an image), and a browser shows its generic page icon.
// Not /favicon.ico, where the app's head icon used to be: a browser may still have that in its
// own icon cache and show it without asking the server. The root layout puts it in every page's
// HTML (so a browser never falls back to /favicon.ico), and TabIcon points its link at it after
// a reset or sign-out. A plain module, so the layout (a server component) can read it.
export const NO_ICON = '/no-icon.png';
