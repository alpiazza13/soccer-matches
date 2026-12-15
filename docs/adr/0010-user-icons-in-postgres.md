# ADR-0010: User icons live in Postgres, sent as data URLs

- Status: accepted
- Date: 2026-12-15

## Context
Users can upload their own icon, shown only to them on the browser tab and in the page header; a new upload replaces the old one. The image has to be stored somewhere the API Lambda can read and write, and travel between the browser and the API, which sits behind API Gateway and Mangum. There are a handful of users, and the browser crops and shrinks every icon to a 128×128 PNG (usually 5–40 KB, capped at 100 KB) before it uploads it.

## Decision
- Store each icon in a Postgres table, `user_icons`: one row per user (the user id is the key), the PNG in a `bytea` column, deleted with the user. An upload is an upsert, so it overwrites the earlier image in place.
- Send it as a base64 PNG data URL in JSON in both directions (`PUT` and `GET /users/me/icon`), not as a multipart upload or a binary response.
- Accept only PNG, checked by signature and header size on the server; the browser always produces PNG.

## Alternatives considered
- S3, with presigned upload and download links. This is the usual place for files, and it scales to many large images. It needs a bucket, IAM permissions for the Lambda, CORS on the bucket and link handling in the frontend: infrastructure only the owner can create, for a few KB per user.
- Binary bodies (multipart upload, `image/png` response). API Gateway has to be told which types are binary, or it mangles them. Base64 costs a third more bytes, a few KB here, and needs no gateway change.
- A column on `users`. Every authenticated request loads the user row, so it would carry the image along. A separate table (with the image column deferred) keeps the profile reads small.

## Consequences
- No new AWS resources, and the icon goes with the account automatically. Backups include the icons.
- The table grows by at most 100 KB per user. If icons ever need to be much larger, or many more users arrive, S3 becomes the better home; the API (data URLs) could stay the same.
- The icon can only be fetched with the JWT, so it can't be a plain `<img src>` URL or a static `<link rel="icon">` in the server's HTML. The page adds it after loading, so the tab shows the browser's generic icon for a moment on each load.
