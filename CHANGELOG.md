# Changelog

All notable changes to this library are documented in this file.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added

- `verify_webhook` knows `email.received`, the mail that reaches a hosted mailbox, and returns a
  `ReceivedWebhookEvent` for it (`ReceivedEmailData`, `ReceivedAttachment`). Before, such a delivery was
  refused as not an event.

### Changed

- `verify_webhook` returns `WebhookEvent | ReceivedWebhookEvent`. Typed code tells them apart with
  `isinstance` before it reads a send's own fields.

### Removed

- Automated test suite, test tooling and CI test steps.

## [0.1.0] - 2026-11-30

### Added

- First public release of the client for the Entropost transactional email API,
  sync (`Entropost`) and async (`AsyncEntropost`): send, batch (up to 100),
  scheduled sends and cancel, read and list the send log, verify webhooks.
