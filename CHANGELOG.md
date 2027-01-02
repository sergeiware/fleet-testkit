# Changelog

All notable changes to this project are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.7.0] - 2027-01-02

### Added

- The `scratch-root` file takes an optional second line that names a mount point. While
  nothing is mounted there, the file counts as unset and one warning says so, so a missing
  data disk never has scratch created on the volume below its mount point. A file with one
  line works as before, and 0.6.0 reads the first line of a file that has two.
- Per-test and per-shard runtime budget reporting (`fleet_testkit.runtime_budget`,
  `[tool.fleet-testkit.runtime_budget]`).
- Source-driven output comparison helper (`fleet_testkit.source_output.compare_sequences`)
  and test-authoring lint rules `TK019` to `TK023` (tautological assertions, mock-call-only
  assertions, excessive patching, type-only assertions, and tests reading back their own
  mocks).

### Changed

- The build no longer caps the `uv_build` version.
- The 500-file collection benchmark compares CPU process-time floors instead of wall-clock
  medians.

### Fixed

- A test that closes or replaces the descriptor of pytest's output capture fails alone, with a
  message that names it. Before, every later test of the same process failed with "Bad file
  descriptor". The capture is rebuilt, so the later tests run and report normally.
- One test that waits for a process no longer stops the other workers. The supervisor used to
  sleep inside `wait` until the process ended, so nobody else could start or end a process.
- The teardown of a test that started no process no longer reads the whole process table.
- The supervisor finds its dead children through the kernel's list of them rather than
  reading the status of every process on the host on every tick and reap.
- `checkout_layout` excludes its nested linked worktree in the primary checkout, so `git add .`
  no longer records it as a submodule on a host with no user-level ignore for that directory.

## [0.6.0] - 2026-12-12

### Added

- First public release: the external lifetime supervisor, managed spawn through
  `fleet_testkit.spawn` and the `managed_spawn` / `managed_run` fixtures, the spawn
  policy audit hook, per-test scratch homes, managed run roots, the residue sweep,
  and the test-authoring lint (rules TK000 to TK018) with its ratcheting baseline.
- The `fleet-testkit-supervisor` and `fleet-testkit-lint` console scripts.
- Settings in the consumer's `[tool.fleet-testkit]` table: `managed_family`,
  `baseline_file`, `session_id_env`, `agent_worktree_dir`, `worktree_sweeper_argv`,
  the `lint` subtable and the `hooks` subtable (`supervisor_protect`,
  `supervisor_protect_when_env`).

### Changed (from the 0.5.0 development builds)

- The supervisor process starts as `python -m fleet_testkit.supervisor_main`, which now
  holds its `main` and the protect-hook loader (`resolve_hook`, formerly in
  `fleet_testkit.settings`). Importing `fleet_testkit` in-process no longer reaches a load
  of a module named by configuration. The `fleet-testkit-supervisor` script points there.

### Fixed (from the 0.5.0 development builds)

- Teardown no longer reports a forced reap for a group whose only remaining member is a
  child that already exited and was adopted by the supervisor. The supervisor now collects
  adopted zombies before it decides whether a group was still alive; before, such a zombie
  read as a live member until the next periodic collection, so a clean test failed with
  "reaped 1 leaked process group(s)" when the supervisor was slow to tick under load.
