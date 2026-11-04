# Repository working conventions

- This is an independent source snapshot. Keep live runtime, databases and credentials outside this repository.
- Preserve `SOURCE-MANIFEST.json`; explicitly register product file changes in `SOURCE-REVISION.json`.
- Run affected tests with the locked Python dependencies; report failures and environment skips separately.
- Keep TEST_ONLY, synthetic data, actual model execution and business acceptance distinct.
- Existing deployment scripts are bound to an earlier environment. Inspect target identity and existing services before any authorized deployment.
- Never commit API keys, SSH private keys, access tokens, business credentials or private configuration.
