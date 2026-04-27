# Platform Implementation Notes

## Purpose
Capture the implementation slices shipped for the control-plane, recovery, rollout, and operator-doc surfaces.

## Shipped Runtime Modules
- `runtime/opentower_cli/reference_library.py`
- `runtime/opentower_cli/company_builder.py`
- `runtime/opentower_cli/rollout_control.py`
- `runtime/opentower_cli/simulation_suite.py`
- `runtime/opentower_cli/cli.py`
- `runtime/opentower_cli/api_server.py`

## Shipped Control-Plane Scope
- Run inspection and evidence review for materialized company runtimes.
- Reference listing, inspection, and promotion through authoritative storage.
- Performance scorecards, governed reorg, checkpoint replay, and resume recovery.
- Family rollout manifests, deterministic simulation suite execution, and staged family activation.

## Deterministic Validation Scope
- Full lifecycle regression: create -> instantiate -> reviewed execution -> performance -> reorg -> reference promotion -> replay -> resume.
- Simulation regressions for the five required negative paths.
- Rollout gating regressions for inactive, simulated, and activated family states.

## Implementation Notes
- The rollout-control layer, deterministic simulation harness, staged family activation, and operator docs ship together as one control-plane surface.
- The rollout layer is repo-scoped by default, and company briefs can override the manifest path for staged validation.
- The simulation harness uses deterministic rollout-root workspaces rather than ambient system temp directories, writes stable suite reports, records manifest status for activation checks, and cleans workspaces as a best-effort post-step.
- Repo-default rollout is explicit, not synthesized: `production/rollout-control/activation-manifest.json` is the authoritative default manifest, and missing manifests resolve inactive rather than auto-active.
- Blueprint generation re-checks rollout activation even when an external `discovery` payload is supplied, so staged rollout cannot be bypassed by injected recommendations.

## Expected Verification Commands
- `PYTHONPATH=runtime python -m pytest tests/test_cli_runtime.py -q`
- `python -m py_compile runtime/opentower_cli/rollout_control.py runtime/opentower_cli/simulation_suite.py runtime/opentower_cli/cli.py runtime/opentower_cli/api_server.py`
