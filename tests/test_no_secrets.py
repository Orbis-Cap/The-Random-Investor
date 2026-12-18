"""The repository is public: no API key, token, password or private key may be committed (owner, 18 Dec).
Keys live only in Vercel's environment variables and the repo's Actions secrets. This scans every tracked file."""
import re
import subprocess

PATTERNS = {
    "GitHub token": r"\b(?:ghp|gho|ghs|ghu|ghr)_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{40,}",
    "Google / Gemini key": r"\bAIza[0-9A-Za-z_-]{35}\b",
    "OpenRouter / OpenAI / Anthropic key": r"\bsk-(?:or-v1-|ant-|proj-)?[A-Za-z0-9_-]{32,}",
    "AWS key": r"\bAKIA[0-9A-Z]{16}\b",
    "Private key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "Key in a URL": r"[?&](?:token|api_key|apikey)=[A-Za-z0-9]{20,}",
    "Key assigned in code": r"(?i)\b(?:tiingo|finnhub|simfin|gemini|openrouter|price)_?api_?key\s*[:=]\s*[\"'][A-Za-z0-9_-]{16,}[\"']",
}


def tracked():
    out = subprocess.run(["git", "ls-files", "-z"], capture_output=True, check=True).stdout
    return [p for p in out.decode().split("\0") if p]


def test_no_secrets_in_tracked_files():
    found = []
    for path in tracked():
        try:
            text = open(path, encoding="utf-8", errors="ignore").read()
        except (IsADirectoryError, FileNotFoundError):
            continue
        for name, rx in PATTERNS.items():
            for m in re.finditer(rx, text):
                found.append(f"{path}: {name} ({m.group(0)[:8]}...)")
    assert not found, "Secrets must never be committed (the repo is public):\n" + "\n".join(found)
