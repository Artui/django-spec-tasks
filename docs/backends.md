# Enqueueing, and where a run executes

`enqueue` is the caller's half. A backend is the other: it asks a queue to call the worker with a run's id.

```python
from django_spec_tasks import enqueue

run_id = enqueue(orders, "refund_order", {"order": "7"}, actor=request.user)
```

It returns the run's id as a string. `actor` is required: pass `None` for a system run, which the spec admits or refuses by its own permissions. Leaving the argument out is a `TypeError`, so an unauthenticated call cannot become a system run by omission.

## What enqueue refuses

Everything that can be refused while the caller is still on the stack is, and a refusal writes no row and sends nothing. A refusal spends no query: the kernel's prelude (`check_call`) reads the call and the principal and touches no table. An impersonation policy or a `carry` of the project's own may query.

| The call | Raises |
| --- | --- |
| a spec name the binding's registry does not hold | `LookupError`, naming the binding and the name |
| a `file` parameter, at any depth, given anything but a string, or a key `default_storage` does not hold | `TypeError`, naming the parameter's path |
| a spec registered after the binding was built that the binding would have refused (below) | `ImproperlyConfigured`, naming the binding and the spec |
| an `actor` with no primary key, such as `AnonymousUser` | `TypeError`, naming `actor=None` |
| an `Impersonating` or an `ActingFor` naming someone who is no saved row of `AUTH_USER_MODEL` | `TypeError`, naming the type |
| a deactivated `actor`, or anyone deactivated in an `Impersonating` or an `ActingFor` | `PrincipalUnavailable` |
| an `Impersonating` the project's policy or the spec's `allow_impersonation` refuses | `NotPermitted` |
| an unknown, missing, mistyped or out-of-choices argument | `InvalidArguments` |
| a principal the spec's class-level permissions refuse | `NotPermitted` |
| a parameter or carried value that JSON would change, or that a JSON column cannot hold (`NaN`, `inf`, a NUL character, half a surrogate pair) | `TypeError`, naming the key |

The check of the call is the kernel's own, run with the binding's `pool_seeds`. Nothing it grants crosses to the worker: the worker checks again.

**The Validator does not run at enqueue.** A stock one queries, needs the row it acts on, and its answer would not hold by the time a worker ran. The worker runs the whole of it.

### A run for more than one person

`actor` also takes the kernel's two principals that name several people. The worker looks everyone up again and dispatches the same shape:

```python
from django_service_specs import ActingFor, Impersonating

# Runs as the customer; code naming ``impersonator`` is handed the staff member.
enqueue(orders, "refund_order", {"order": "7"}, actor=Impersonating(actor=staff, subject=customer))

# Runs only while every link may run it; ``user`` is the chain.
enqueue(orders, "refund_order", {"order": "7"}, actor=ActingFor((staff, customer)))
```

The row's `people` column holds a `(kind, id)` pair for each person, by the name of their side for an impersonation and as a list under `acting_for` for a chain. It is null for a plain user and for a system run. A user's key is the value of the user model's own key field, even on a subclass that declares another primary key. `actor_pk` holds the first person's key, the staff member here, so the run is theirs to read and [not the customer's](operating.md#who-reads-an-impersonated-run).

An impersonation needs the kernel's `SERVICE_SPECS_IMPERSONATION_POLICY`. It is asked at `enqueue` and again in the worker, so a right withdrawn in between [ends the run](worker.md#a-run-for-more-than-one-person).

**Upgrading to 0.6.0: migrate, update every worker, and only then enqueue for two people.** A 0.5.0 worker does not read `people`, so it would run such a row as the staff member alone.

### A spec the binding refuses

Some declarations cannot hold as written. `TaskBinding` refuses such a spec where it is built, naming the binding and the spec:

- one the kernel's `check_seeds` refuses under the binding's `pool_seeds`, such as a parameter named like a registered seed, a keyword of the service nothing fills, an optional read over a keyword that requires it, or a Validator field named `request` or `view`;
- one that presents a list of files, which the kernel's `file_output` refuses.

A binding is usually built in a `spec_tasks` module, so the project fails at startup rather than at a call. A refused binding is not registered. The seeds are the binding's, so a spec one binding refuses may be sound on another. A spec registered on the registry after the binding was built is checked by `enqueue`, before any row is written.

### A file crosses as a storage key

An upload is a live object, and a queue carries JSON. Save it with `default_storage` first and pass the name it returns where the spec declares the `file` parameter:

```python
key = default_storage.save(f"uploads/{upload.name}", upload)
enqueue(imports, "import_orders", {"attachment": key}, actor=request.user)
```

`enqueue` asks `default_storage.exists(key)` for each `file` parameter, at any depth (in an array, in an object, in an array of objects), and refuses a key it does not hold, or one storage refuses to look up (such as `../outside.csv` on `FileSystemStorage`), with a `TypeError` naming the path, such as `'rows[1].doc'`. The row stores the key as given. The worker opens it with `default_storage.open(key)` and hands the Validator that `File` in the parameter's place, so the spec reads an opened file exactly as it would an upload; every file it opened is closed once the call, `present` and the saving of a file result have returned or raised. A key deleted between the enqueue and the run makes the open raise, and the run ends `FAILED`.

`enqueue` checks that a key exists, never whose it is: a view that forwards a key a user sent lets the spec open any file `default_storage` holds. Pass the key your own code saved, or check the caller's claim to it before `enqueue`.

Both directions use `default_storage`: a project whose uploads live elsewhere saves a copy there. Nothing here deletes the key; the upload's lifetime is the project's.

### What JSON would change

A queue stores JSON, and what it hands a worker is what survived. Django Tasks accepts some values that do not survive: a tuple comes back a list, bytes a string, a mapping with integer keys keeps them in one backend and loses them in the next. `enqueue` compares each parameter with its own round trip and refuses the difference, so the parameters a worker sees are the ones the caller wrote. Pass what a JSON body would carry.

`binding.carry(actor)`, when set, is held to the same rule. It is handed the `actor` as given, so for a run naming several people that is the `Impersonating` or the `ActingFor`, before the policy has been asked. Its result is recorded on the row and offered to the call context as `carried`, here and again in the worker, so a seed resolver reads the same value in both.

## When the message is sent

The row is written in the caller's transaction and the backend is asked on commit:

- inside `atomic`, nothing is sent before the block commits;
- if the block rolls back, nothing is sent and there is no row;
- a backend that raises at commit (a broker that is down) does not cancel the callbacks the project registered after it, and leaves the row `PENDING`. The row is what makes the lost message recoverable, so the sweep asks again.

The callback is registered with `robust=True` on the alias the row was written to.

## Choosing a backend

Name the backend on the binding. It is never chosen by what imports: `django.tasks` imports on any Django 6, and its default backend runs a task inline on the caller's thread, so a choice by availability would pick that in a project running Celery.

### Django Tasks

```python
from django_spec_tasks.backends.django_tasks_backend import DjangoTasksBackend

orders = TaskBinding(name="orders", registry=registry, backend=DjangoTasksBackend())
```

`DjangoTasksBackend(alias="default", queue=None)` sends to the `TASKS` entry `alias`, and to `queue` on it when one is named. The framework is `django.tasks` from Django 6.0 and the `django-tasks` backport below it; install the backport with the `django-tasks` extra.

The module defines its task at the top level, as Django Tasks requires: a worker finds a task again by its dotted path, which must resolve to the task itself. The task is built against the `default` entry of `TASKS`, as any `@task` is, so `TASKS` needs one.

`django.tasks` on its own is not a deployment. Core ships `ImmediateBackend`, which runs the task on the caller's thread, and `DummyBackend`, which runs nothing; it has no worker and no durable backend. For production run `django-tasks-db` and its `db_worker`, or use Celery.

### Celery

```python
from django_spec_tasks.backends.celery_backend import CeleryBackend

orders = TaskBinding(name="orders", registry=registry, backend=CeleryBackend())
```

`CeleryBackend(queue=None)` sends the run, with the run's id as Celery's `task_id` so a log line names the run. Install the `celery` extra.

The task is registered under the name `django_spec_tasks.run_spec`, spelled out and never derived from the module path, because messages already on a broker carry it. It is registered by importing the module, which the app does in `ready()` whenever `celery` is installed: a worker finds a message's task in its own registry, so a task built later, inside a call, would pass every test that sends and runs in one process and be missing from every real worker. Route it with `task_routes`, keyed by that name.

The package sets nothing else, each because the row already answers it:

| Not set | Why |
| --- | --- |
| retries | a re-run is the sweep's fresh enqueue of the same id, the same in either world |
| `acks_late` | your acknowledgement and visibility timeout apply; a second copy finds the claim taken |
| result backend | the result is on the row (`ignore_result=True`) |
| beat | the package schedules nothing |
| routing | no queue by default; `task_routes` decides |

## What your project owns

The package asks a queue to call the worker; the deployment is yours.

| | Django Tasks | Celery |
| --- | --- | --- |
| the worker process | `db_worker`, or your backend's | `celery worker` |
| its queues | `TASKS` entries and `QUEUES` | `task_routes`, `-Q` |
| the scheduler for the sweep | a cron job or your scheduler | Celery beat, or cron |
