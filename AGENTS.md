# PyLaunchpad Agent Rules

Universal rules for autonomous agents working in this repository.

## Component Map

- Database models in `pylaunchpad/models/` inherit from `BaseModel`.
- API endpoints in `pylaunchpad/api/v1/` use explicit response models from `pylaunchpad/schemas/`.
- All password hashes use `hash_password` in `pylaunchpad/auth/security.py`.
- Polar.sh webhooks verify Standard Webhooks HMAC-SHA256 signatures with timestamp checks.

## Local development

Use `pylaunchpad init` for a local development key. Keep the generated
`.env` out of Git. Supply production credentials through the deployment
environment as described in [DEPLOY.md](DEPLOY.md).

## Verification

Run `python -m pytest -v tests/` from the repository root.
