from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .path_compat import path_from_user_input
from .platform_bootstrap import DETERMINISTIC_EXPORT_TIMESTAMP


DEFAULT_ROLLOUT_MANIFEST = Path("production") / "rollout-control" / "activation-manifest.json"
DEFAULT_FIXTURE_SET_ID = "current-demo-fixtures"
DEFAULT_FIXTURE_VERSION = DETERMINISTIC_EXPORT_TIMESTAMP
DEFAULT_REQUIRED_SIMULATION_SUITE_ID = "deterministic-core-safety-v1"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _write_json(path: Path, payload: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _supported_family_ids() -> list[str]:
    # Import lazily to avoid a module cycle with company_builder.
    from .company_builder import FAMILY_PROFILES

    return sorted(FAMILY_PROFILES)


def rollout_manifest_path(root: Path, manifest_path: str | Path | None = None) -> Path:
    if manifest_path is None:
        return (root / DEFAULT_ROLLOUT_MANIFEST).resolve()
    return path_from_user_input(manifest_path, root=root).resolve()


def current_fixture_metadata(root: Path) -> dict[str, str]:
    return {
        "fixture_set_id": DEFAULT_FIXTURE_SET_ID,
        "fixture_version": DEFAULT_FIXTURE_VERSION,
        "fixture_manifest_root": (root / "production" / "platform-bootstrap" / "fixtures").resolve().as_posix(),
    }


def _default_family_entry(
    *,
    family_id: str,
    default_active: bool,
    fixture_metadata: dict[str, str],
) -> dict[str, Any]:
    entry = {
        "family_id": family_id,
        "activation_state": "active" if default_active else "inactive",
        "required_simulation_suite_ids": [DEFAULT_REQUIRED_SIMULATION_SUITE_ID],
        "suite_results": (
            {
                DEFAULT_REQUIRED_SIMULATION_SUITE_ID: {
                    "suite_id": DEFAULT_REQUIRED_SIMULATION_SUITE_ID,
                    "status": "passed",
                    "suite_run_id": None,
                    "result_path": None,
                    "fixture_set_id": fixture_metadata["fixture_set_id"],
                    "fixture_version": fixture_metadata["fixture_version"],
                    "executed_at_utc": fixture_metadata["fixture_version"],
                    "last_passed_at_utc": fixture_metadata["fixture_version"],
                    "last_failed_at_utc": None,
                }
            }
            if default_active
            else {}
        ),
        "fixture_set_id": fixture_metadata["fixture_set_id"],
        "fixture_version": fixture_metadata["fixture_version"],
        "last_suite_id": DEFAULT_REQUIRED_SIMULATION_SUITE_ID if default_active else None,
        "last_suite_status": "passed" if default_active else "not_run",
        "last_suite_run_id": None,
        "last_result_path": None,
        "last_passed_at_utc": fixture_metadata["fixture_version"] if default_active else None,
        "last_failed_at_utc": None,
        "activated_at_utc": fixture_metadata["fixture_version"] if default_active else None,
        "notes": (
            "Bootstrap-activated against deterministic fixture exports."
            if default_active
            else "Inactive until the required deterministic simulation suite passes."
        ),
    }
    return entry


def default_rollout_manifest(root: Path, *, default_active: bool) -> dict[str, Any]:
    fixture_metadata = current_fixture_metadata(root)
    return {
        "generated_at_utc": _utc_now_iso(),
        "fixture_set_id": fixture_metadata["fixture_set_id"],
        "fixture_version": fixture_metadata["fixture_version"],
        "families": {
            family_id: _default_family_entry(
                family_id=family_id,
                default_active=default_active,
                fixture_metadata=fixture_metadata,
            )
            for family_id in _supported_family_ids()
        },
    }


def seed_rollout_manifest(
    root: Path,
    *,
    manifest_path: str | Path | None = None,
    default_active: bool,
) -> dict[str, Any]:
    path = rollout_manifest_path(root, manifest_path)
    payload = default_rollout_manifest(root, default_active=default_active)
    _write_json(path, payload)
    return payload


def load_rollout_manifest(
    root: Path,
    *,
    manifest_path: str | Path | None = None,
) -> dict[str, Any]:
    path = rollout_manifest_path(root, manifest_path)
    if path.exists():
        payload = _read_json(path)
        if isinstance(payload.get("families"), dict):
            return payload
    return default_rollout_manifest(root, default_active=False)


def _family_entry(
    payload: dict[str, Any],
    *,
    family_id: str,
) -> dict[str, Any]:
    families = payload.get("families", {})
    if not isinstance(families, dict) or family_id not in families:
        raise ValueError(f"Unknown rollout family: {family_id}")
    entry = families[family_id]
    if not isinstance(entry, dict):
        raise ValueError(f"Invalid rollout entry for family: {family_id}")
    return entry


def _required_suite_ids(entry: dict[str, Any]) -> list[str]:
    required = [str(item).strip() for item in entry.get("required_simulation_suite_ids", []) if str(item).strip()]
    return required or [DEFAULT_REQUIRED_SIMULATION_SUITE_ID]


def _suite_results(entry: dict[str, Any]) -> dict[str, dict[str, Any]]:
    normalized: dict[str, dict[str, Any]] = {}
    raw_results = entry.get("suite_results", {})
    if isinstance(raw_results, dict):
        for key, value in raw_results.items():
            if not isinstance(value, dict):
                continue
            suite_id = str(value.get("suite_id", key)).strip() or str(key).strip()
            if not suite_id:
                continue
            normalized[suite_id] = {
                "suite_id": suite_id,
                "status": str(value.get("status", "not_run")).strip() or "not_run",
                "suite_run_id": str(value.get("suite_run_id", "")).strip() or None,
                "result_path": str(value.get("result_path", "")).strip() or None,
                "fixture_set_id": str(value.get("fixture_set_id", "")).strip() or None,
                "fixture_version": str(value.get("fixture_version", "")).strip() or None,
                "executed_at_utc": str(value.get("executed_at_utc", "")).strip() or None,
                "last_passed_at_utc": str(value.get("last_passed_at_utc", "")).strip() or None,
                "last_failed_at_utc": str(value.get("last_failed_at_utc", "")).strip() or None,
            }
    last_suite_id = str(entry.get("last_suite_id", "")).strip()
    if last_suite_id and last_suite_id not in normalized:
        normalized[last_suite_id] = {
            "suite_id": last_suite_id,
            "status": str(entry.get("last_suite_status", "not_run")).strip() or "not_run",
            "suite_run_id": str(entry.get("last_suite_run_id", "")).strip() or None,
            "result_path": str(entry.get("last_result_path", "")).strip() or None,
            "fixture_set_id": str(entry.get("fixture_set_id", "")).strip() or None,
            "fixture_version": str(entry.get("fixture_version", "")).strip() or None,
            "executed_at_utc": str(entry.get("last_passed_at_utc") or entry.get("last_failed_at_utc") or "").strip() or None,
            "last_passed_at_utc": str(entry.get("last_passed_at_utc", "")).strip() or None,
            "last_failed_at_utc": str(entry.get("last_failed_at_utc", "")).strip() or None,
        }
    return normalized


def _missing_simulation_coverage(entry: dict[str, Any], *, fixture_metadata: dict[str, str]) -> list[str]:
    suite_results = _suite_results(entry)
    missing: list[str] = []
    for suite_id in _required_suite_ids(entry):
        suite_entry = suite_results.get(suite_id)
        if not isinstance(suite_entry, dict):
            missing.append(f"missing_required_suite:{suite_id}")
            continue
        suite_status = str(suite_entry.get("status", "not_run")).strip() or "not_run"
        if suite_status != "passed":
            missing.append(f"suite_status:{suite_id}:{suite_status}")
        suite_fixture_version = str(suite_entry.get("fixture_version", "")).strip()
        if suite_fixture_version != fixture_metadata["fixture_version"]:
            missing.append(
                f"suite_fixture_version:{suite_id}:{suite_fixture_version or 'none'}!=expected:{fixture_metadata['fixture_version']}"
            )
    return missing


def show_rollout_gates(
    root: Path,
    *,
    manifest_path: str | Path | None = None,
    family_id: str | None = None,
) -> dict[str, Any]:
    payload = load_rollout_manifest(root, manifest_path=manifest_path)
    fixture_metadata = current_fixture_metadata(root)
    families = payload.get("families", {})
    if family_id:
        entry = _family_entry(payload, family_id=family_id)
        families = {family_id: entry}
    return {
        "manifest_path": rollout_manifest_path(root, manifest_path).as_posix(),
        "fixture_set_id": fixture_metadata["fixture_set_id"],
        "fixture_version": fixture_metadata["fixture_version"],
        "families": families,
    }


def record_simulation_suite(
    root: Path,
    *,
    family_id: str,
    suite_payload: dict[str, Any],
    manifest_path: str | Path | None = None,
) -> dict[str, Any]:
    path = rollout_manifest_path(root, manifest_path)
    payload = load_rollout_manifest(root, manifest_path=manifest_path)
    fixture_metadata = current_fixture_metadata(root)
    entry = _family_entry(payload, family_id=family_id)
    entry["fixture_set_id"] = fixture_metadata["fixture_set_id"]
    entry["fixture_version"] = fixture_metadata["fixture_version"]
    entry["last_suite_id"] = str(suite_payload.get("suite_id", DEFAULT_REQUIRED_SIMULATION_SUITE_ID)).strip()
    entry["last_suite_status"] = str(suite_payload.get("status", "failed")).strip()
    entry["last_suite_run_id"] = str(suite_payload.get("suite_run_id", "")).strip() or None
    entry["last_result_path"] = str(suite_payload.get("report_path", "")).strip() or None
    suite_id = entry["last_suite_id"]
    suite_results = _suite_results(entry)
    suite_results[suite_id] = {
        "suite_id": suite_id,
        "status": entry["last_suite_status"],
        "suite_run_id": entry["last_suite_run_id"],
        "result_path": entry["last_result_path"],
        "fixture_set_id": fixture_metadata["fixture_set_id"],
        "fixture_version": fixture_metadata["fixture_version"],
        "executed_at_utc": str(suite_payload.get("executed_at_utc", _utc_now_iso())).strip(),
        "last_passed_at_utc": None,
        "last_failed_at_utc": None,
    }
    if entry["last_suite_status"] == "passed":
        entry["last_passed_at_utc"] = str(suite_payload.get("executed_at_utc", _utc_now_iso())).strip()
        suite_results[suite_id]["last_passed_at_utc"] = entry["last_passed_at_utc"]
        suite_results[suite_id]["last_failed_at_utc"] = None
    else:
        entry["last_failed_at_utc"] = str(suite_payload.get("executed_at_utc", _utc_now_iso())).strip()
        entry["activation_state"] = "inactive"
        suite_results[suite_id]["last_failed_at_utc"] = entry["last_failed_at_utc"]
    entry["suite_results"] = suite_results
    payload["generated_at_utc"] = _utc_now_iso()
    _write_json(path, payload)
    return entry


def activate_family(
    root: Path,
    *,
    family_id: str,
    manifest_path: str | Path | None = None,
) -> dict[str, Any]:
    path = rollout_manifest_path(root, manifest_path)
    payload = load_rollout_manifest(root, manifest_path=manifest_path)
    fixture_metadata = current_fixture_metadata(root)
    entry = _family_entry(payload, family_id=family_id)
    missing = _missing_simulation_coverage(entry, fixture_metadata=fixture_metadata)
    if missing:
        raise ValueError(
            f"Family '{family_id}' cannot be activated; missing simulation coverage: {', '.join(missing)}"
        )
    entry["activation_state"] = "active"
    entry["activated_at_utc"] = _utc_now_iso()
    payload["generated_at_utc"] = _utc_now_iso()
    _write_json(path, payload)
    return entry


def require_family_activation(
    root: Path,
    *,
    family_id: str,
    manifest_path: str | Path | None = None,
) -> dict[str, Any]:
    payload = load_rollout_manifest(root, manifest_path=manifest_path)
    fixture_metadata = current_fixture_metadata(root)
    entry = _family_entry(payload, family_id=family_id)
    missing = _missing_simulation_coverage(entry, fixture_metadata=fixture_metadata)
    if str(entry.get("activation_state", "inactive")).strip() == "active" and not missing:
        return entry
    required = _required_suite_ids(entry)
    coverage_status = ", ".join(missing) if missing else f"activation_state:{entry.get('activation_state', 'inactive')}"
    raise ValueError(
        f"Family '{family_id}' is not activated for fixture version {fixture_metadata['fixture_version']}; "
        f"required simulation coverage: {', '.join(required) or DEFAULT_REQUIRED_SIMULATION_SUITE_ID}; "
        f"coverage_status={coverage_status}"
    )
