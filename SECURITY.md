# Security

Report a vulnerability privately to the maintainers. Do not open a public issue that includes keys, patient data or a working exploit.

- The SDK trusts the `Actor` your application passes in. Authenticate the user before you create one.
- `verify_timeline` finds records or history edited outside the library. It cannot find an edit by someone who rebuilds the whole history.
- Set `CLINESTRA_MODE=production` to refuse definitions that have not been approved.
- Do not commit `*.db`, `*.key` or `.env*`.
