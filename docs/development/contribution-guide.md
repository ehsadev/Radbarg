# Contributing

Start with the [dashboard](../roadmap.md), linked milestone, and [contributor instructions](../../AGENTS.md). Record the affected step, inputs, expected output and checks in the milestone. Update the activity and issue log with observed results. Keep contract decisions in the [architecture reference](../architecture.md) and benchmark evidence in the [evaluation protocol](../evaluation.md) and checked-in reports.

- **Extend a capability** in its package and wire concrete adapters at the entry point. For a new model adapter, implement the [answer provider contract](../../src/answers/application.py) and keep HTTP, credentials, timeout and provider parsing in [providers](../../src/providers).
- **Change PDF processing** under [ingestion](../../src/ingestion) and test one-based physical pages, excerpts and provenance in the CLI/demo or worker entry point affected by the change. Keep raw excerpt data available when normalizing searchable text.
- **Change persistent behavior** through application ports and database adapters. Update [Alembic migrations](../../migrations/versions) when the schema changes and verify ownership, retries and deletion with a disposable database.
- **Change ranking or answer quality** using versioned evaluation data and recorded run configuration. Review excerpts for semantic support even when citation IDs validate.
- **Validate the contribution** with the commands in [developer setup](getting-started.md). Use controlled substitutes for provider, identity and OCR boundaries in offline tests. Record separate live checks only when they are actually run.

Submit focused changes with the tests or documentation needed to explain the behavior. Keep credentials and private PDF excerpts out of fixtures and reports.
