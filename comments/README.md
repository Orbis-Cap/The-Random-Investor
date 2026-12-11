# Comments

Self-hosted comments, written by `api/comments.js` (the Vercel function) after an AI moderator reads them.

- `<thread>.jsonl`: approved comments, one JSON object per line. `thread` is `general` or a company id.
- `held/<thread>.jsonl`: comments the moderator was unsure about, waiting for the owner. The owner approves
  or rejects them on the owner desk (`/admin`); the inbox job moves or removes them.

Kept permanently, like the record. Each build copies the approved comments into `site/data/comments.json`
so the monthly offline archive carries them. Only a name, the text, the time and a hashed address (for the
one-a-minute limit, never shown) are stored.
