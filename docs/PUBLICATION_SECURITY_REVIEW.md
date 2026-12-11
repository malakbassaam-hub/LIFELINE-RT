# Publication security review

Date: 2026-12-11

## Scope

This review covers the independent public tree published at `https://github.com/malakbassaam-hub/LIFELINE-RT`. The original LIFELINE repository and deployment were not accessed for writing.

## Exclusions

The public tree excludes:

- API keys, session credential files, and fault tokens.
- `.env`, key, certificate, and private-key files.
- QNX SDK files, licensed system images, QNX build trees, and target images.
- Raw production recordings and the continuous raw master; only the approved lightweight preview is included.
- Internal handoff/task logs, coordination files, and owner-only production planning.
- Python caches, compiled artifacts, logs, and temporary files.
- The full production archive and judges package, which are stored separately.

## Automated scan results

| Check | Result |
|---|---|
| Session fault-token string | 0 hits |
| Session Gemini key string | 0 hits |
| Personal Windows home path | 0 hits |
| API-key / GitHub-token patterns | 0 hits |
| Private-key blocks | 0 hits |
| `.env`, `*.key`, `*.pem`, token or credential files | none |
| QNX images, SDK archives, VM disks, or system images | none |
| Unexpected archives | none |
| Public tree size | about 12.8 MB |
| Files in public tree | 171 after final docs and PDF additions |

One pattern hit is a documentation example showing the dummy guest value `GEMINI_API_KEY=proxy-transport`; it is not a credential.

## License and attribution review

- Project code: MIT, `LICENSE`.
- Fonts: SIL OFL 1.1, license texts in `licenses/` and `app/web/fonts/`.
- Python license text included in `licenses/`.
- No QNX source, SDK headers, binaries, or images are redistributed. The minimal host test-double headers are original and identified as non-QNX.
- No third-party stock footage, music, or trademarks are included.
- The product is synthetic and decision-support only.

## Operational note

The session API key was removed from the host after all Gemini-dependent tasks finished. The public repository contains no key and the QNX guest never received the real key.
