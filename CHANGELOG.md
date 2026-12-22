# Changelog

## [Unreleased]

## [0.6.0] — 2026-12-22

### Added

- **A run may be for more than one person.** `enqueue(actor=)` takes the kernel's `Impersonating` or
  `ActingFor`, and the worker looks everyone up again and dispatches the same shape. An impersonated
  run runs as the subject, with the actor handed to code that names `impersonator`. The kernel's
  `SERVICE_SPECS_IMPERSONATION_POLICY` is asked at `enqueue` and again in the worker. A right
  withdrawn in between, or one person deleted or deactivated, ends the run `AUTHORIZATION_LAPSED`,
  and it never runs as whoever remains.
  - Each person is a saved row of `AUTH_USER_MODEL`; anyone else is a `TypeError` before a row
    exists. Each goes through the binding's `resolve_actor`.
  - **The run belongs to whoever started it.** `actor_pk` is the actor's key, or the first link's.
    The subject, and a chain's later links, read the run only if the binding's `can_read` says so.
  - `carry` and `around_run` are handed the `Impersonating` or the `ActingFor`. One that reads
    `.pk` off its principal needs to pick a person before you enqueue for two.
- **`SpecRun.people`**, a nullable JSON column holding a `(kind, id)` pair for each person, with a
  migration. It is null for a plain user, a system run and every older row, which run by `actor_pk`.
  The admin shows it on a run's page.

  **Upgrade in this order: migrate, update every worker, then enqueue for two people.** A 0.5.0
  worker does not read the column, and would run such a row as the staff member alone.

### Changed

- **Requires `django-service-specs>=0.50.0`** (from 0.49.0). **Breaking there: `impersonator` is a
  reserved name.** A spec or a seed of your own that declares it is refused where it is declared, so
  rename it, and a callable that takes it is handed the staff member or `None`.
- **Breaking for a custom `resolve_actor` that answers `None`, an anonymous user or anything with
  no `pk`: the run now ends `AUTHORIZATION_LAPSED`** with `PrincipalUnavailable`. It used to go on:
  `None` ran it as the system run, which a spec may admit where it would refuse the user, and
  anything else was handed to the spec as the principal. Raise `PrincipalUnavailable` or answer a
  user with a `pk`, and enqueue with `actor=None` what is meant to run as the system. The default
  resolver is unaffected.

### Fixed

- **A user subclass with a primary key of its own is recorded by the user model's key.** Multi-table
  inheritance with a separate `parent_link` gave a run the child's key, which the worker looked up
  among users, finding someone else or nobody. `read_run` matches the owner the same way. A row already
  written keeps the key it holds: check any such run that is still pending.

### Removed

- **Python 3.10.** `requires-python` is `>=3.11`; Python 3.10 reached its end of life in October
  2026. 0.5.0 is the last release that supports it, and pip keeps an install on 3.10 there. No
  supported Django version is dropped.

## [0.5.0] — 2026-12-22

### Changed

- **Breaking: a `TaskBinding` refuses a spec the kernel's `check_seeds` refuses under its
  `pool_seeds`**, with `ImproperlyConfigured` naming the binding and the spec, and is not
  registered. A project whose registry holds one now fails where the binding is built, usually at
  the import of its `spec_tasks` module. **Some of these specs used to run.** What is refused, and
  the fix:
  - a parameter named like a registered seed, which every `enqueue` refused: rename it;
  - a positional-only parameter with no default, which failed in the worker: make it a keyword, or
    give it a default;
  - a keyword nothing fills, which failed in the worker: declare it, give it a default, or register
    the seed on the binding;
  - a callable whose signature cannot be read, such as `dict`, which failed in the worker: wrap it
    in a function;
  - an optional read over a keyword that requires it, which **ran when the value was sent**: mark
    the read `required=True` and drop any `default` it declares, or give the keyword a default;
  - an array read with no `items` over a keyword annotated with its element, such as `list[int]`,
    which **ran**: declare `items`.

  A `progress_reporter` is held to the same rules, and one at fault **ran** where a synchronous run
  never reported.
- **`enqueue` makes the same check for a spec registered after the binding was built**, before any
  row is written.
- **Requires `django-service-specs>=0.49.0`** (from 0.47.0), the first release whose `check_seeds`
  refuses a Validator field named `request` or `view`. A spec with one **used to run**, and the
  binding now refuses it: rename the field, and what callers send. 0.48.0's `ConflictingArguments`
  ends a run `INVALID`, as its base does.

## [0.4.0] — 2026-12-18

### Changed

- **Requires `django-service-specs>=0.47.0`** (from 0.33.0). `ContextRowNotFound`, which `enqueue`
  now raises where it raised a plain `ServiceNotFound` for a missing scope, ends a run `REFUSED`
  as its base does, and a test holds it. No other change in the kernel's 0.34.0 to 0.47.0 asks
  anything of this package.

### Documentation

- **A spec with `context_arguments` runs in the worker.** Its arguments are stored with the run,
  the worker asks `build` again for a view of its own, and a refusal there is recorded as the
  spec's own. A test runs one end to end, and the worker page says so.

## [0.3.0] — 2026-12-01

### Changed
- A spec presenting a file through the kernel's `FilePresenter` is accepted by `TaskBinding` and `enqueue`. The worker saves the `FileResult`'s bytes with `default_storage` under `django_spec_tasks/<run id>/<filename>` and stores `{"file": {"key", "filename", "content_type", "size"}}` as the output, where `key` is the name storage returned. `max_output_bytes` bounds that JSON, never the file. A file object is streamed to storage and closed; bytes or chunks are read whole. The save runs inside `around_run`, before the run's input files close, so a result that reads its input saves. Nothing deletes a saved file: retention is the project's, as `docs/operating.md` says. A file the kernel's `file_output` refuses, such as a list of files, is still refused, naming the binding and the spec.
- A `file` parameter, at any depth, takes a storage key in place of the `TypeError` that refused the spec. `enqueue` refuses a value that is not a string, a key `default_storage.exists` denies, or one it refuses to look up (a `SuspiciousFileOperation`, such as `../x`), with a `TypeError` naming the parameter's path (such as `'rows[1].doc'`), and writes no row. The worker opens each key with `default_storage.open` and hands the Validator the `File` in its place, closing every one after the call; a key gone by then ends the run `FAILED`.

## [0.2.0] — 2026-11-14

### Changed
- **Breaking:** a `TaskBinding` whose registry holds a spec presenting a file through the kernel's `FilePresenter` is refused with `ImproperlyConfigured`, naming the spec and saying file results are not stored by runs. A spec registered on the binding later is refused the same way at `enqueue`, which writes no row and sends nothing. A file the kernel's `file_output` refuses outright, such as one presented by a `LIST` selector, is refused the same way with the kernel's reason. Such a run used to fail at the write of its output.
- The `django-service-specs` floor is 0.33.0, the first release with `file_output`.
- `SpecRun.binding`, `spec_name`, `actor_pk`, `instance_pk`, `refusal_class` and `refusal_code` are `TextField`s rather than `CharField(max_length=255)`, in migration `0002_text_columns`, so a binding or spec name, a primary key, a refusal's class name or its code longer than 255 characters is stored whole. Before, Postgres refused a long name at enqueue and a long key at the terminal write, past every handler, leaving the run `RUNNING` (under `atomic=False` the service's work had already committed), and a refusal code was silently clipped to 255 characters. Pre-1.0 schema change: the migration alters the six columns.
- The API reference's docstrings are restored.
- The operating and worker pages state the defaults of `lease`, `max_attempts` and `max_output_bytes`, and the E001 entry says a router is refused for reads as well as writes.

## [0.1.0] — 2026-11-08

### Added
- `SpecRun`, the durable record of one run, with `RunState` and `TERMINAL_STATES`. All its columns are in the first migration, and a system check refuses a router that sends it away from the default alias.
- `TaskBackend`, the one-method protocol a queue implements.
- `TaskBinding`, the frozen object that chooses a run's registry, backend, principal resolver and bounds. Bindings register under their name, a duplicate raises naming it, and `AppConfig.ready` discovers each app's `spec_tasks` module.
- `enqueue(binding, spec_name, params, *, actor)`: refuses what cannot cross (a spec with a `file` parameter, a principal with no primary key, a parameter or carried value JSON would change) and runs the kernel's prelude with the binding's pool seeds while the caller is on the stack; a refusal writes no row and sends nothing.
- The run row is written in the caller's transaction and the backend is asked on commit with `robust=True` on the row's alias, so a broker that is down at commit cancels no later callback and leaves the run `PENDING`.
- `DjangoTasksBackend(alias="default", queue=None)`: sends to Django Tasks (`django.tasks` from Django 6.0, the `django-tasks` backport below it).
- `CeleryBackend(queue=None)`: a task registered under the stable name `django_spec_tasks.run_spec`, `ignore_result`, the run id as Celery's `task_id`; registered when the app imports the module at startup.
- `run_spec(run_id)`, the worker: claims a row with a compare-and-swap, finds the binding and the spec, resolves the principal, calls `dispatch` and `present`, and records the ending with a write conditioned on `(pk, state, attempts)`. A second copy of a message runs nothing.
- One transaction around the call, `present`, the terminal write and `on_finish` for a service with `atomic=True`; none for `atomic=False` or a selector. A worker that lost its claim commits nothing.
- `run_state_for(error)`, the state each kernel refusal ends a run in. Anything else is `FAILED`. A service whose target is gone ends `REFUSED` with `kind="not_found"`; a selector finding nothing ends `SUCCEEDED` with it.
- Output past `max_output_bytes`, measured with `DjangoJSONEncoder`, ends `OUTPUT_TOO_LARGE` under either `atomic` value and is never truncated.
- Progress written to the run's row, through `progress_using` when the binding names an alias. A report that cannot be written is logged and dropped.
- `sweep_runs` and the `sweep_spec_runs` command re-ask the backend for pending runs it seems to have lost and end lapsed running ones: back to `PENDING` when the spec declares `idempotent=True` with attempts to spare, otherwise `ABANDONED`; `SPEC_UNAVAILABLE` when the binding or spec is gone. Every move is a compare-and-swap on `(state, attempts)`, and `on_finish` runs for the states the sweep writes. `grace` is measured from `SpecRun.asked_at`, the last ask, so a backed-up queue gets one message per `grace` rather than per sweep, and `limit` is per binding, lapsed rows first, so one binding cannot starve another. The project schedules it; the package ships no schedule.
- `read_run` returns a frozen `RunStatus` to a run's owner or to whoever `can_read` allows, and never carries `params`, `carried`, `traceback`, `actor_pk` or `refusal_class`; a stranger, an unknown id, a malformed id and another binding's run raise the same `NotPermitted`. `state_of` answers the state alone for trusted callers.
- `prune_runs` and the `prune_spec_runs --older-than DAYS` command delete finished runs in batches and never a pending or running one; there is no default age.
- `SpecRun` is registered read-only in the admin: no add, change, delete or actions; `params`, `carried` and `output` are hidden, and refused as URL lookups, unless a subclass sets `show_payloads`.
- A page on composing with django-domain-events with no import in either direction: an event starting a run, a service firing inside a run, a run finishing and firing an event, and a delayed run, built on `carry=`, `around_run=` and `on_finish=`; it states the one-database condition, that a replay is a new run, attribution against authorization, and why a run is not a delivery.

[Unreleased]: https://github.com/Artui/django-spec-tasks/compare/v0.6.0...HEAD
[0.6.0]: https://github.com/Artui/django-spec-tasks/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/Artui/django-spec-tasks/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/Artui/django-spec-tasks/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/Artui/django-spec-tasks/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/Artui/django-spec-tasks/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/Artui/django-spec-tasks/compare/v0.0.0...v0.1.0
