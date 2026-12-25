# Connect a product to live research

Lifecycle: active
Role: guide
Project: live-interviewer
Updated: 2026-12-25

Related:
- references: use-cases.md

A product launcher pairs a private context manifest with one trusted Python module. Use a separate manifest and launcher per product. The adapter can expose several environments, each with its own tools, permissions and record bindings.

## Start with the fictional purchasing example

From the repository root run

```bash
./scripts/start_live.sh examples/purchasing/manifest.json \
  --connector examples/purchasing/connector.py --target 104 --provider local
```

Open **Investigations** and select **Product tools**. Choose the quote query and try `SELECT supplier, cents FROM quotes WHERE selected = 1`. Switch from order 104 to order 205. The earlier investigation retains its original target. The example uses an in-memory projection and has no change operations.

## Define the boundary

The launcher supplies `--connector /trusted/path/to/connector.py`. This is executable Python with the local user's privileges. Keep code, endpoints, credentials and product policies under the maintainer's control. Neither a model request nor a data file can choose a plugin module. Store private product code outside the public tool checkout.

1. Export `connectors(manifest, product)`. Verify the expected manifest and product. Return instances of `live.connectors.Connector` with stable, distinct IDs. Return the same environment identity across launches. Never reuse an ID for a different service.
2. Set `label`, `environment` and `guidance`. Explain the product's entities, data relationships and limits. Keep credentials and case values out of the guidance. Use `models` to restrict the permitted live and text providers. Set `offline=True` only if every operation is local.
3. Group tools under `capabilities`. Each `Capability` has an operator label, a data disclosure, a default and an optional disabled reason. A disabled or unchecked group has no callable tools. An installed adapter can preselect its environment with `default=True`. A project without an adapter keeps local document search.
4. Implement `bind(location)` as a pure validator for an operator-supplied ID or URL. Return an empty dictionary for no record or a JSON object with `id`, a canonical `location` and a human `label`. Include any required view or subrecord. Reject foreign hosts and unrelated query parameters. Never accept a replacement endpoint or credentials from the browser.
5. Declare `Tool` definitions with a name, group, description, allowed scalar parameters and required fields. Accepted types are string, integer and boolean. Limit lengths, constrain IDs, and use enums for closed choices. Set `required_scope` for operations requiring an additional checked local source. `needs_target` defaults to true.
6. Implement asynchronous `inspect(tool, args, target)`. Resolve the record from the server-supplied target. Validate ownership of every child ID. Return compact JSON and timestamps or raise `Unavailable` with a safe explanation. Use paging for long responses. Never return credentials, transport error bodies or unrestricted files.

## Available helpers

- `JsonEndpoint` performs bounded HTTPS GET requests on a configured origin. Build routes from validated parameters. It follows no redirects.
- `fixed_ssh` accepts a host, identity and fixed command owned by the connector. Supply validated structured parameters on stdin. The model never writes a command. Prefer a dedicated, restricted account. Limit response size and runtime.
- `select_rows` supports a constrained SQLite SELECT with a VM instruction budget. Build a fresh in-memory projection of rows the operator authorized first. The helper does not implement tenancy for you. It cannot attach the underlying database. Use Python 3.11 or newer.
- If a service can reuse record numbers, set `require_identity=True`. Return a stable `record_key` in the snapshot. The coordinator pins that key to the investigation. Compare it with the identity of each read before returning evidence. Refuse mismatches.
- For optional document vision, put `kind="image"` tools in a separate unchecked group. Return `SourcePage` with a single bounded PNG, locator and question. The text worker inspects it without tools, and the request counts against the research budget. Only the reading and locator enter the evidence log.
- `snapshot(target, groups)` returns small comparable facts such as application revision, effective rules and change number. Honor checked groups. Do not fetch a whole data set in this method. The coordinator checks a pinned record at a low frequency.
- To link an operator-driven browser, implement `open_demo(target, update)`, set `demo` and `demo_group`, and return a handle with a watcher task, a `suspended` flag and an async `close()`. Follow the configured origin only. Never copy passwords or form contents into the activity journal.

## Enable isolated experiments deliberately

Enable `allows_experiments` only when the adapter guarantees isolation. Put active tools in a separate capability with `kind="experiment"` and a cost disclosure. The operator can deselect them or set the experiment budget to zero. A plan must identify the target, effect and reason. A five-second window precedes submission.

| Callback | Contract |
|---|---|
| `plan(tool, args, target)` | Pure description. Refuse when isolation cannot be guaranteed. |
| `experiment(tool, args, operation)` | Use `operation.id` as a stable external idempotency key. Persist the receipt before the first change. Call `operation.check()` before each step and `operation.activity(kind, message)` to describe it. Use only a separate test resource. Return a summary and comparable evidence. |
| `reconcile(operation)` | Read by the previous ID. Return a status of completed, failed, running or unknown. A completed result may include evidence. Never resubmit. |
| `cleanup(operation)` | Confirm ownership, stop only the isolated resources, then return true only if cleanup is verified. Refuse deletion on an ownership mismatch. |

Cancellation can happen at every await. End child processes in a finally block and leave evidence of any unconfirmed external action. A startup recovery may poll a confirmed running job. An unknown outcome blocks automatic resubmission. Never rely on a prompt alone to prevent writes to a demonstration record.

## Verify the adapter

Test a second record, a foreign ID, a disabled group, an interrupted request, cleanup ownership, unavailable deployment, changed snapshot and a stale result. Verify that no live data enters the public repository. Exercise the [acceptance scenarios](use-cases.md) before enabling writes for a product.
