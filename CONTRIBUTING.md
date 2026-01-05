# Contributing

Thanks for your interest in contributing.

Guidelines:

- Fork the repository and create a branch for your feature or fix.
- Follow existing code style. Use `black` for formatting and `isort` for imports if available.
- Run tests before submitting a PR:

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
PYTHONPATH=src pytest
```

- Keep changes small and focused; include tests for bug fixes and new features.
- For security issues, please contact the repository owner directly instead of opening a public issue.
