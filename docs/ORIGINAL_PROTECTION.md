# Protection of the original LIFELINE

The original repository, Render deployment, public URL, environment variables, credentials, and engineering package were never modified. Only the supplied read-only judges package was used as input.

| Check | Result |
|---|---|
| SHA-256 of the supplied package before work | `7517343142d31ec7b62be95d547162ca8a61642b8d8cde87fad005164b536723` |
| Package `MANIFEST.sha256` before work | all entries OK |
| Same package SHA-256 after work | recorded in `evidence/host/original_unchanged.txt` |
| Extracted copy re-hashed after work | recorded in `evidence/host/original_unchanged.txt` |
| Secrets or original URLs in copied source | none found |
| Deployment files (Dockerfile, render.yaml, fly.toml, railway.toml) | not copied |
| Original repository/deployment writes | none |
| New publication target | `https://github.com/malakbassaam-hub/LIFELINE-RT` (independent) |

The new public repository is a fresh, independent tree. It does not share git history with, write to, or deploy over the original LIFELINE project.
