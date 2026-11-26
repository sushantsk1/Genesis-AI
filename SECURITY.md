# Security Policy

## Reporting a Vulnerability

Please report security issues privately to the repository owner rather than opening a public issue.

## Security Boundaries in Genesis AI

1. **No Secrets in Public Branches or Exports:** `NVIDIA_API_KEY` and GitHub tokens live only in local `.env` or GitHub Actions encrypted secrets. They must never enter `main`, `world-state`, `public/data/`, or logs.
2. **Owner-Only World Mutation:** GitHub issue commands (`genesis-command` label) are processed only when the issue author's immutable numeric GitHub user ID matches `config/owner.toml`, the repository matches, and the JSON schema + initial payload hash validate.
3. **Untrusted Text Handling:** Model dialogue and creator messages are untrusted fictional data. All public text is sanitized, length-bounded, escaped with React/DOM `textContent` (no `dangerouslySetInnerHTML`), and checked against public safety rules.
4. **No Arbitrary Execution:** Citizen cognition uses a strict Pydantic schema selecting only from server-generated candidate IDs.
