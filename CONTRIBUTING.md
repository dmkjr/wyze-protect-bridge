# Contributing to Wyze Protect Bridge

Thank you for helping maintain and improve **Wyze Protect Bridge**!

## Getting Started
1. Fork and clone the repository.
2. Read [`AGENTS.md`](AGENTS.md) for architecture invariants and [`docs/ROADMAP.md`](docs/ROADMAP.md) for open roadmap items.
3. Make your changes using Python 3.13 standard library modules only (no external runtime dependencies in `onvif-bridge/`).

## Running Tests Locally
```bash
python3 -m compileall -f -q onvif-bridge/ tests/
python3 -m unittest discover -s tests -v
```

## Pull Request Checklist
- [ ] All unit and integration tests pass.
- [ ] New environment variables are documented in `.env.example`, `docker-compose.yml`, and `README.md`.
- [ ] `CHANGELOG.md` is updated under the next release section.
- [ ] No real LAN IPs, real camera MACs, or Wyze API keys are present in diffs or test fixtures.
