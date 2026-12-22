# django-spec-tasks

Runs a `django-service-specs` spec (the kernel's) as a background task. A project builds a
`TaskBinding`, calls `enqueue`, and reads a `SpecRun` row. It depends on Django and the kernel
alone, never on DRF or on another transport. Celery and the `django-tasks` backport are extras,
each imported by one backend module.

**The queue decides where the code runs; the row decides whether it ran.** `enqueue` checks the
call, writes the row, and asks the backend on commit. The worker claims the row, resolves the
principal, and calls the kernel's `dispatch` and `present`. A queue may lose or repeat a message
without harm, which is what lets one protocol hold every queue.

## Commands

- What CI checks, except the version matrix, PostgreSQL, the lowest declared versions, the
  install shapes, the scan of the history for secrets and the bump of a release branch:
  `make lint format-check test docs-build && uv run pre-commit run --all-files`
- One test file: `uv run pytest tests/test_checks.py --no-cov`. Without `--no-cov` it fails the
  100% coverage gate, which counts the whole package.
- On PostgreSQL: set `SPEC_TASKS_TEST_DATABASE=postgres` and the `PG*` variables.
- The lowest declared versions: `uv lock --resolution lowest-direct --refresh`, then
  `uv sync --frozen --all-groups --all-extras --python 3.11` and `uv run --no-sync pytest`.
  Restore `uv.lock` afterwards, because it records the resolution mode.
- One install shape: install the package with one extra or none, and no dev group, in a
  virtualenv of its own, then run `scripts/queue_shape.py --extra "<extra>"` with that Python.

Style, layering, comment length and the like are checks, in `pyproject.toml` and
`.pre-commit-config.yaml`; their messages say what to do.

## Where code goes

- `binding/` holds `TaskBinding`, `caller/` holds `enqueue`, `worker/` runs a claimed row,
  `sweep/` answers lost and dead runs and prunes, `read/` answers who may see a run, `storage/`
  handles file parameters and results, `backends/` holds one module per queue. `types/` holds
  value types, and nothing that acts.
- The package root holds the version and the app config. Anything else goes in a subpackage
  named for a concern, whose `__init__.py` is empty. `admin/`, `checks/` and `models/` re-export,
  because Django or a project imports from them.
- A helper that one file uses stays in it, with a leading underscore. One that several files
  share goes in that subpackage's `utils.py`.
- A public name is in the root's `__all__`, in `__init__.pyi`, and has an entry in
  `docs/reference.md`. The backends are the exception: each is imported by its own path, because
  importing it imports a queue.

## Boundaries

- **The worker always checks again.** A permission check cannot say what it granted, so no grant
  crosses to the worker. A run allowed at `enqueue` and refused later ends
  `AUTHORIZATION_LAPSED`.
- **A run for several people never runs as one of them.** `people` names everyone in an
  `Impersonating` or an `ActingFor`, and each goes through the binding's own `resolve_actor`; the
  kernel's resolver would skip a stricter one. A person who is gone, or a non-null
  `people` that no `enqueue` wrote, ends the run. Falling back to `actor_pk` would run it as the
  staff member.
- **Only a null `actor_pk` is a system run.** A resolver that answers nobody ends the run: `None`
  handed on would promote a deleted user's run to the system.
- **A run belongs to whoever started it**, whose key is `actor_pk`. A subject learns of an
  impersonated run only if the binding's `can_read` says so.
- **No declaration is copied onto the row.** `idempotent` and `atomic` are read from the
  registered spec when they are needed, so a changed spec answers with what it declares now.
- **Every write to a row after its creation is one conditional `UPDATE`** on its state and
  attempt count, never a read and then a save. A worker that lost its claim must write nothing.
- **Under `atomic=True` the service's work and the row's final state commit together.** That is
  why a system check refuses a database router that sends `SpecRun` off the default alias, where
  the kernel opens its transaction.
- **A fault's words go in `traceback`, never in `refusal_detail`**, which `read_run` shows.
- **Every refusal to read a run is the same `NotPermitted`**, so an id cannot be probed.

## Decisions that look like mistakes

- **The root `__init__.py` serves some names lazily.** Django imports the package before a model
  may be imported, so a name whose module reaches `models/` goes in `_LAZY_EXPORTS`. A plain
  import of one makes the package fail with `AppRegistryNotReady`.
- **`binding/` types a run as `Any`.** Naming the model there would make `TaskBinding`
  unimportable before the app registry is ready.
- **The system check looks the model up in the registry**, because `apps.py` imports the check
  before the registry is ready.
- **`apps.py` imports the Celery backend whenever `celery` is installed.** A Celery worker finds a
  task by name in its own registry. A task registered by `enqueue` alone passes every eager test
  and is unknown to every real worker.
- **Celery gets no retry, late acknowledgement or result backend.** The row and the sweep already
  answer each of them.

## Tests

- No DRF in any environment the suite runs in.
- A binding registers itself when it is built. A fixture in `tests/conftest.py` restores the
  registry after each test, so a test may build one freely.
- A test that holds on one database only says so with a `skipif` and its reason.
- When several checks can refuse the same input, choose an input that only the check under
  test refuses, and assert its message.
- Coverage sees `if a and b` as one branch. Have a test that fails without each condition.
- Never fake a `DispatchResult`: get one from the kernel.

## Types

- `Any` only where the type really is `Any`, as a principal or a spec's arguments are.

## Traps

- **A queued message outlives a deploy.** Django Tasks stores the dotted path of `_run_spec` in
  `backends/django_tasks_backend.py`, and Celery the name `django_spec_tasks.run_spec`. Moving or
  renaming either loses the messages already sent.
- **SQLite stores what PostgreSQL refuses**: a NUL, or half a surrogate pair. A value from a
  service or an error goes through `storable_json` or `_storable` before a write, or the write
  raises and the run stays `RUNNING`.
- **A new column is null on every older row**, and an older worker ignores it. Say what null
  means, and in the CHANGELOG the order to deploy in.

## Releasing

- A merge to `main` publishes only when the version in `version.py` has no tag yet. A release
  is a PR from `release/X.Y.Z` that includes `make release-bump VERSION=X.Y.Z`.
- If a step of the release job fails, re-run the job, whichever step it was. Once the tag exists,
  a re-run on the tagged commit skips the upload and does the rest. Never push the tag by hand:
  it stands for a finished upload, so the re-run would never make one.
- PyPI trusts the workflow file `release.yml` and the environment `pypi` by name. Renaming
  either breaks the next release, and no check here fails first.
