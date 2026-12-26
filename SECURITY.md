# Security policy

## Reporting a vulnerability

Please do not publish API tokens, account credentials, private PGN files, or other sensitive information in an issue. For a suspected security vulnerability, use GitHub's private vulnerability reporting feature if it is enabled for this repository.

## Token handling

- Use a dedicated Lichess BOT account and a token with only the required `bot:play` scope.
- Never commit tokens, `.env` files, or screenshots that expose credentials.
- Revoke a token immediately if it is exposed.
- CHESS-AI's current token flow is intended to keep the token in process memory; inspect any local modifications before relying on that behavior.
