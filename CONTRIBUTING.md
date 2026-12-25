# Contributing

Thanks for considering a contribution to Groundwire.

1. Open an issue for substantial changes so the approach can be discussed.
2. Create a focused branch and keep pull requests small.
3. Add or update tests for behavior changes.
4. Run `pytest` before submitting.
5. Never commit API keys, tokens or personal data.

Provider adapters should implement the async `search(query, limit)` contract and return normalized `SearchResult` objects. Keep provider-specific response parsing inside the adapter.

Maintainer: Vighnesh.
