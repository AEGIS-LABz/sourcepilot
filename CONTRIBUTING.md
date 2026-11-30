# Contributing to SourcePilot

Read the [custom license](LICENSE) before using or forking the project. Noncommercial evaluation and contribution forks are permitted under its terms. Commercial use requires written permission from Sarvesh Sehra.

## Proposing a change

Explain the user problem, expected behaviour and a reproducible example in an issue. Use synthetic input and remove credentials, personal information and private quotations. Discuss substantial behaviour changes before implementing them.

For a pull request, describe the resulting behaviour, checks performed and screenshots for visual changes. Tests and CI must not send paid provider requests. Document bounded live-provider experiments separately.

## Engineering rules

- Calculate money with Decimal and integer paise. AI structures input and drafts text.
- Preserve source data and timestamps. Keep unknown stock, shipping and tax information explicit.
- Reject hard specification conflicts. Do not silently change requirements.
- Preserve revision guards and human review. Supplier messages and orders require explicit user action.
- Keep credentials out of logs, screenshots, URLs and fixtures.
- Use semantic tables, labelled controls and keyboard-accessible interactions.

Run API tests, frontend tests, lint and the production build from the [README](README.md#run-locally). Include regression coverage for meaningful defects.

By intentionally submitting a contribution, you confirm that you have the right to submit it and permit inclusion under the repository license. You retain your original contribution's ownership unless separately agreed.
