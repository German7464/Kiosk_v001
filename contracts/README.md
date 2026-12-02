# Shared client contracts

The protocols here apply to the existing Kiosk components carried forward on the `MVP` branch. Consult the [MVP capability map](../docs/MVP_CAPABILITIES.md) for their role and the [MVP ledger](../docs/MVP_PROGRESS.md) for measured compatibility in a candidate. The [Pages release contract](../docs/STAGE6_PAGE_RELEASE_CONTRACT.md) defines the shared Pages and native-review path.

## Wire protocols

[Native device delivery v1](device-delivery-v1/README.md) defines the isolated server/Android pilot metadata, enrollment and receipt API beside the unchanged Events package format. Current implementation/acceptance is recorded only in the progress ledger.

[Interrupted/incremental capture](device-delivery-v1/TRANSFER_RESUME.md) adds exact byte ranges and bounded transfer semantics without changing trust or the frozen lab protocol.

[Events package v1](events-v1/README.md) documents the existing Python format. Documentation edition 1 describes the compatibility
tuple `(1, events, events-v1, 1)`; changing this document does not negotiate a new
wire version. Source validation remains authoritative for existing behavior;
resolve discrepancies with ChatGPT Work before implementing a divergent client.

The [advisory discovery protocol](device-discovery-v1/README.md) defines the additive untrusted hint mechanism.

## Contract fixtures

Run from the repository root with the existing Python dependencies installed:

```powershell
python -m contracts.events_examples --output logs/contract-examples
```

The destination must not exist. The generator uses synthetic data only, exports
through the real exporter, and checks every case with the independent verifier.
`expected.json` is the cross-platform oracle; `results.json` records the Python
run. Package bytes depend on the checked-out resource files; use one agreed
commit when comparing clients. Generated files belong outside tracked sources.

Requirements/status remain in [the specification](../docs/TZ_RECONCILED.md) and
[the single ledger](../docs/TZ_PROGRESS.md). See [workstation roles](../docs/TWO_PC_WORKFLOW.md#ownership-and-working-copy).
