# Comments

Self-hosted comments, written by `api/comments.js` (the Vercel function) after an AI moderator reads them.
They live on the **`comments` branch**, not main: Vercel never deploys that branch (vercel.json `git.deploymentEnabled`),
so comments can't use up the daily deploy allowance. This folder on main holds only this note.

- `<thread>.jsonl`: approved comments, one JSON object per line. `thread` is `general` or a company id.
- `held/<thread>.jsonl`: comments the moderator was unsure about, waiting for the owner. The owner approves
  or rejects them on the owner desk, which moves or deletes them on the branch directly.

Kept permanently, like the record. Each build in GitHub Actions copies the approved comments into `site/data/comments.js`
so the monthly offline archive carries them. Only a name, the text, the time and a hashed address (for the
one-a-minute limit, never shown) are stored.
