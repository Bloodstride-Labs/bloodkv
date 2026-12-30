# Contributing

Read [AGENTS.md](AGENTS.md) and use the [PR template](.github/pull_request_template.md). Keep protocol, storage and client code in Blood. Run the checks in the README in an isolated development environment. Changes to command semantics need a differential example against Redis and a negative test for invalid input. Changes to snapshots need restart and interrupted-write coverage. Never use real customer data in a test.
