# Reporting sensitive issues

Please avoid putting credentials, private prompts, source snapshots or other sensitive details in a public issue. Use GitHub's private reporting option if it is available on this repository. Otherwise, contact the maintainer through the contact information on the [maintainer profile](https://github.com/lvyufeng) to arrange a private exchange.

Include the affected version, platform, expected behavior and impact. Use synthetic examples and redact identifiers.

## Local data

Review the [installation guide](docs/installation.md) before installing. The plugin runs with the local user's permissions. Only share inputs that the configured model provider may process. Treat generated patches, test commands and Make targets as code requiring review.

Job directories may contain prompts, selected source code, verification output, patches and session references. Avoid uploading those directories or a live dashboard. The dashboard includes project labels and job identifiers.
