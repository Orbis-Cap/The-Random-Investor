"""Check everything visitors can download before it is published (owner, 18 Dec: "hope it is safe and has no
compromising info or secrets"). That is the served site (site/) and what the monthly archive zips
(events, config, data, proofs, research).

It stops the build if it finds:
  - an API key, token or private key (the patterns of tests/test_no_secrets.py),
  - the value of any secret the build can see (Vercel and Actions put them in the environment),
  - an email address, other than GitHub's no-reply ones and those inside SEC filings quoted in research packs,
  - held comments, owner-desk files, moderator notes or the hashed addresses of commenters,
  - a company-website document (research/*/web/, kept only in TRI-private) or any PDF, Word file, zip, .env or key file,
  - an internal document (handover, process notes).

Run: python3 tools/public_check.py   (exit 1 with a list of findings, else prints a one-line OK)
"""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TREES = ["site", "events", "config", "data", "proofs", "research"]
SKIP_DIRS = {"research/cache", "node_modules", "__pycache__"}
NUMERIC = ("data/prices/", "data/sample/prices/", "data/rates/", "data/sample/rates/")   # closes only: name check, no text scan

KEYS = {
    "GitHub token": r"\b(?:ghp|gho|ghs|ghu|ghr)_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{40,}",
    "Google / Gemini key": r"\bAIza[0-9A-Za-z_-]{35}\b",
    "OpenRouter / OpenAI / Anthropic key": r"\bsk-(?:or-v1-|ant-|proj-)?[A-Za-z0-9_-]{32,}",
    "AWS key": r"\bAKIA[0-9A-Z]{16}\b",
    "Private key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "Key in a URL": r"[?&](?:token|api_key|apikey|key)=[A-Za-z0-9_-]{20,}",
    "Authorization header": r"(?i)\b(?:bearer|token)\s+[A-Za-z0-9_.-]{30,}",
}
# Secrets the build may see. Their values must never appear in a public file.
SECRET_ENV = ["ADMIN_PATH", "ADMIN_PASSWORD", "ADMIN_PASSWORD_HASH", "DESK_KEY", "DESK_KEY_OLD", "GITHUB_TOKEN", "TRI_PRIVATE_TOKEN",
              "FINNHUB_API_KEY", "GEMINI_API_KEY", "OPENROUTER_API_KEY", "MISTRAL_API_KEY", "SAMBANOVA_API_KEY", "GROQ_API_KEY", "ANTHROPIC_API_KEY", "TIINGO_API_KEY", "PRICE_API_KEY",
              "SIMFIN_API_KEY", "ALPACA_KEY_ID", "ALPACA_SECRET_KEY", "MASSIVE_API_KEY", "TWELVE_DATA_API_KEY", "FMP_API_KEY", "ALPHAVANTAGE_API_KEY", "BUTTONDOWN_API_KEY", "GITLAB_TOKEN", "SEC_CONTACT"]
EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b")
EMAIL_OK = re.compile(r"@users\.noreply\.github\.com$|@example\.(?:com|org)$", re.I)
PRIVATE_TEXT = {
    "held comments path": r"comments/held/",
    "owner desk path": r"\bdesk/(?:notes|asks|lock)",
    "sealed private row": r"\"sealed\"\s*:",
    "commenter address hash": r"\"(?:ip|ip_hash|iphash|addr)\"\s*:",
    "moderator note": r"\"(?:mod|moderator|mod_note|mod_reason)\"\s*:",
}
BAD_EXT = (".pdf", ".doc", ".docx", ".zip", ".env", ".pem", ".key", ".p12", ".sqlite", ".db")
BAD_NAME = re.compile(r"(?i)handover|process[-_ ]?notes|\.env(\.|$)|credentials|secret")
COMMENT_KEYS = {"id", "name", "body", "at", "parent"}


def files(root):
    for tree in TREES:
        for d, dirs, names in os.walk(os.path.join(root, tree)):
            rel = os.path.relpath(d, root).replace(os.sep, "/")
            dirs[:] = [x for x in dirs if f"{rel}/{x}" not in SKIP_DIRS and x not in SKIP_DIRS]
            for n in names:
                yield f"{rel}/{n}"


def scan(root=ROOT, env=os.environ):
    found = []
    secrets = {k: env[k] for k in SECRET_ENV if len(env.get(k) or "") >= 8}
    for path in files(root):
        low = path.lower()
        if "/web/" in path and path.startswith("research/"):
            found.append(f"{path}: a company-website document (these stay in TRI-private)")
        if low.endswith(BAD_EXT):
            found.append(f"{path}: a {os.path.splitext(low)[1]} file has no place in a public download")
        if BAD_NAME.search(os.path.basename(path)):
            found.append(f"{path}: looks like an internal or secret file")
        if path.startswith(NUMERIC) or low.endswith((".webp", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".ots", ".mp4", ".woff2")):
            continue
        try:
            text = open(os.path.join(root, path), encoding="utf-8", errors="ignore").read()
        except OSError:
            continue
        # Visitors write comments.js themselves: a pasted look-alike key or an email there must not be able to stop
        # every deploy, so only the secret values and the comment fields are checked in it.
        visitor_text = path == "site/data/comments.js"
        for name, rx in ({} if visitor_text else KEYS).items():
            for m in re.finditer(rx, text):
                found.append(f"{path}: {name} ({m.group(0)[:8]}...)")
        for k, v in secrets.items():
            if v in text:
                found.append(f"{path}: contains the value of the secret {k}")
        quoted_filings = path.startswith("research/") or path.startswith("site/data/research/")
        if not quoted_filings and not visitor_text:
            for m in EMAIL.finditer(text):
                if not EMAIL_OK.search(m.group(0)):
                    found.append(f"{path}: email address {m.group(0)[:3]}...@{m.group(0).split('@')[1]}")
        for name, rx in PRIVATE_TEXT.items():
            if path.startswith("site/") and not visitor_text and re.search(rx, text):
                found.append(f"{path}: {name}")
    cjs = os.path.join(root, "site", "data", "comments.js")
    if os.path.exists(cjs):
        s = open(cjs, encoding="utf-8").read()
        try:
            data = json.loads(s[s.index("=") + 1:].strip().rstrip(";"))
            for thread, rows in data.items():
                for c in rows:
                    extra = set(c) - COMMENT_KEYS
                    if extra:
                        found.append(f"site/data/comments.js: comment {c.get('id')} in {thread} carries {sorted(extra)}")
        except ValueError as e:
            found.append(f"site/data/comments.js: unreadable ({e})")
    return found


def main():
    found = scan()
    if found:
        print("PUBLIC FILES CHECK FAILED: these would be published to anyone who visits or downloads the site:", file=sys.stderr)
        for f in found[:200]:
            print("  " + f, file=sys.stderr)
        sys.exit(1)
    print("public files check: OK (no keys, secret values, emails, private comments, desk files or company-website documents)")


if __name__ == "__main__":
    main()
