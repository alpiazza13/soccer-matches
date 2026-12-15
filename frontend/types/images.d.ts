// Types for image imports (`import appIcon from './icon.png'` in app/page.tsx, #77). next-env.d.ts has the
// same reference, but Next.js generates that file on `next dev`/`next build` and it is git-ignored,
// so CI's `tsc`, which runs before the build on a fresh checkout, would not see it.
/// <reference types="next/image-types/global" />
