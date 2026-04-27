from __future__ import annotations

import ast
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


DEFAULT_BOOTSTRAP_ROOT = Path("production") / "platform-bootstrap"
DEFAULT_AUDIT_FILE = DEFAULT_BOOTSTRAP_ROOT / "migration-audit.json"
DEFAULT_REFERENCE_SEED_DIR = DEFAULT_BOOTSTRAP_ROOT / "reference-seeds"
DEFAULT_REFERENCE_FIXTURE_DIR = DEFAULT_BOOTSTRAP_ROOT / "fixtures"
DETERMINISTIC_EXPORT_TIMESTAMP = "2026-01-01T00:00:00+00:00"

SCAN_ROOTS = [
    "runtime",
    "org",
    "plans",
    "agent_runtime",
    "README.md",
    "README_CN.md",
    "AGENT_GUIDE.md",
    "pyproject.toml",
]
SCAN_SUFFIXES = {".py", ".md", ".yaml", ".yml", ".toml", ".json"}
SCAN_SKIP_DIRS = {".git", ".humanize", ".venv", "__pycache__", ".pytest_cache", "production"}
INSTANCE_SKELETON_DIRS = [
    "artifacts",
    "runs",
    "logs",
    "budgets",
    "org-versions/v1",
    "memories/working",
    "memories/episodic",
    "memories/semantic",
    "memories/archive",
]
TRACKED_GLOBAL_CONFIG_PATHS = {"org/company.yaml", "org/skills.yaml"}
TRACKED_SHARED_STORAGE_PATHS = {
    "production/session-logs",
    "production/session-state",
    "production/session-state/active.md",
    "production/session-transcripts",
    "production/session-outputs",
    "production/companies",
    "production/platform-bootstrap",
}

FAMILY_BY_DEPARTMENT = {
    "game": "interactive_product_studio",
    "finance": "regulated_analysis_risk",
    "drama": "narrative_content_studio",
}

SYNTHETIC_FAMILY_BOOTSTRAP = {
    "project_delivery_firm": {
        "base_department_id": "game",
        "source_department_id": "delivery-bootstrap-core",
        "source_department_name": "Delivery Bootstrap Core",
        "applicability_boundaries": [
            "Derived from the game demo shape and intended only as a default bootstrap seed for project delivery firms.",
            "Prefer promoted delivery-specific references once real delivery evidence is available.",
        ],
    },
    "operations_heavy_operator": {
        "base_department_id": "finance",
        "source_department_id": "operations-bootstrap-core",
        "source_department_name": "Operations Bootstrap Core",
        "applicability_boundaries": [
            "Derived from the finance demo shape and intended only as a default bootstrap seed for operations-heavy operators.",
            "Prefer promoted operations-specific references once real operations evidence is available.",
        ],
    },
}

BOUNDARIES_BY_DEPARTMENT = {
    "game": [
        "Current repo shape is game-specific and should not be treated as the universal topology.",
        "Use as a seed for interactive product or studio companies, not as a default for regulated or delivery-heavy businesses.",
    ],
    "finance": [
        "Current repo shape emphasizes strategy, risk, and compliance loops rather than end-to-end transactional operations.",
        "Use as a seed for regulated analysis or risk-oriented companies, not as a default for content or game companies.",
    ],
    "drama": [
        "Current repo label is drama, but the long-term family target is broader narrative or content studio operations.",
        "Use as a seed for scripted content or narrative studio workflows, not as a universal media topology.",
    ],
}


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _export_timestamp(*, deterministic: bool = True) -> str:
    if deterministic:
        return DETERMINISTIC_EXPORT_TIMESTAMP
    return _utc_now_iso()


def _write_json(path: Path, payload: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def _iter_repo_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for rel in SCAN_ROOTS:
        candidate = root / rel
        if candidate.is_file():
            files.append(candidate)
            continue
        if not candidate.is_dir():
            continue
        for path in candidate.rglob("*"):
            if any(part in SCAN_SKIP_DIRS for part in path.parts):
                continue
            if path.is_file() and path.suffix.lower() in SCAN_SUFFIXES:
                files.append(path)
    return sorted(set(files))


def _source_scan(root: Path) -> dict[str, list[dict[str, Any]]]:
    findings = {
        "global_config_references": [],
        "production_path_references": [],
        "department_literal_references": [],
    }
    for path in _iter_repo_files(root):
        rel_path = path.relative_to(root).as_posix()
        for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            stripped = line.strip()
            if "company.yaml" in stripped or "skills.yaml" in stripped:
                findings["global_config_references"].append(
                    {"path": rel_path, "line": line_no, "text": stripped}
                )
            if "production" in stripped:
                findings["production_path_references"].append(
                    {"path": rel_path, "line": line_no, "text": stripped}
                )
            if any(token in stripped for token in ('"game"', '"finance"', '"drama"', "'game'", "'finance'", "'drama'")):
                findings["department_literal_references"].append(
                    {"path": rel_path, "line": line_no, "text": stripped}
                )
    return findings


def _call_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def _path_parts(node: ast.AST) -> list[str] | None:
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        left = _path_parts(node.left)
        right = _path_parts(node.right)
        if left is not None and right is not None:
            return left + right
        return None
    if isinstance(node, ast.Call) and _call_name(node.func) == "Path" and node.args:
        return _path_parts(node.args[0])
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, (ast.Name, ast.Attribute)):
        return []
    return None


def _normalized_path(node: ast.AST) -> str | None:
    parts = _path_parts(node)
    if not parts:
        return None
    return "/".join(part for part in parts if part)


def _normalized_runtime_path(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name) and node.id == "production_root":
        return "production"
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        left = _normalized_runtime_path(node.left)
        right = _normalized_runtime_path(node.right)
        if left and right:
            return f"{left}/{right}"
    return _normalized_path(node)


class _MigrationAuditVisitor(ast.NodeVisitor):
    def __init__(self, rel_path: str) -> None:
        self.rel_path = rel_path
        self.scope: list[str] = []
        self.sites = {
            "repo_global_config_loads": [],
            "shared_runtime_storage_sites": [],
            "hardcoded_department_routing_sites": [],
        }

    def _scope_name(self) -> str:
        if not self.scope:
            return "<module>"
        return ".".join(self.scope)

    def _append_site(self, kind: str, node: ast.AST, target: str, detail: str) -> None:
        self.sites[kind].append(
            {
                "path": self.rel_path,
                "line": getattr(node, "lineno", 0),
                "symbol": self._scope_name(),
                "target": target,
                "detail": detail,
            }
        )

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    def visit_Call(self, node: ast.Call) -> None:
        func_name = _call_name(node.func)
        if func_name == "_load_yaml" and node.args:
            path = _normalized_path(node.args[0])
            if path in TRACKED_GLOBAL_CONFIG_PATHS:
                self._append_site(
                    "repo_global_config_loads",
                    node,
                    path,
                    f"loads repo-global config from {path}",
                )
        if func_name in {"load_company_config", "load_skills_catalog"}:
            target = "org/company.yaml" if func_name == "load_company_config" else "org/skills.yaml"
            self._append_site(
                "repo_global_config_loads",
                node,
                target,
                f"delegates to {func_name} before command execution",
            )
        if func_name == "RuntimeLayout":
            for keyword in node.keywords:
                path = _normalized_runtime_path(keyword.value)
                if path in TRACKED_SHARED_STORAGE_PATHS:
                    self._append_site(
                        "shared_runtime_storage_sites",
                        keyword,
                        path,
                        f"routes repo-global runtime storage through RuntimeLayout.{keyword.arg}",
                    )
        self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> None:
        path = _normalized_runtime_path(node.value)
        if path in TRACKED_SHARED_STORAGE_PATHS:
            self._append_site(
                "shared_runtime_storage_sites",
                node,
                path,
                f"declares or writes shared storage path {path}",
            )
        self.generic_visit(node)

    def visit_AnnAssign(self, node: ast.AnnAssign) -> None:
        if node.value is not None:
            path = _normalized_runtime_path(node.value)
            if path in TRACKED_SHARED_STORAGE_PATHS:
                self._append_site(
                    "shared_runtime_storage_sites",
                    node,
                    path,
                    f"declares or writes shared storage path {path}",
                )
        self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant) -> None:
        if isinstance(node.value, str) and node.value in FAMILY_BY_DEPARTMENT:
            self._append_site(
                "hardcoded_department_routing_sites",
                node,
                node.value,
                f"legacy department literal '{node.value}' still appears in runtime code",
            )
        self.generic_visit(node)


def _collect_runtime_migration_map(root: Path) -> dict[str, list[dict[str, Any]]]:
    findings = {
        "repo_global_config_loads": [],
        "shared_runtime_storage_sites": [],
        "hardcoded_department_routing_sites": [],
    }
    seen: dict[str, set[tuple[str, int, str, str]]] = {key: set() for key in findings}
    runtime_root = root / "runtime" / "opentower_cli"
    for path in sorted(runtime_root.rglob("*.py")):
        rel_path = path.relative_to(root).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel_path)
        visitor = _MigrationAuditVisitor(rel_path)
        visitor.visit(tree)
        for kind, rows in visitor.sites.items():
            for row in rows:
                marker = (row["path"], row["line"], row["symbol"], row["target"])
                if marker in seen[kind]:
                    continue
                seen[kind].add(marker)
                findings[kind].append(row)
    for rows in findings.values():
        rows.sort(key=lambda row: (row["path"], row["line"], row["target"]))
    return findings


def _skill_rows_by_department(skills_cfg: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for skill in skills_cfg.get("skills", []):
        if not isinstance(skill, dict):
            continue
        out.setdefault(str(skill.get("department", "")), []).append(skill)
    return out


def _build_seed_package(
    *,
    department: dict[str, Any],
    department_skills: list[dict[str, Any]],
) -> dict[str, Any]:
    department_id = str(department["id"])
    skill_rows = [dict(skill) for skill in department_skills if isinstance(skill, dict)]
    phase_counts = Counter(str(skill.get("phase", "")) for skill in department_skills)
    return {
        "reference_id": f"{department_id}-provisional-seed",
        "reference_level": "provisional_reference",
        "source_department_id": department_id,
        "source_department_name": department.get("name"),
        "proposed_family": FAMILY_BY_DEPARTMENT.get(department_id, "custom_family"),
        "owner": department.get("owner"),
        "agents": list(department.get("agents", [])),
        "skills": skill_rows,
        "skill_catalog": {"skills": skill_rows},
        "phase_counts": dict(sorted(phase_counts.items())),
        "interfaces": department.get("interfaces", {}),
        "goals": list(department.get("goals", [])),
        "applicability_boundaries": BOUNDARIES_BY_DEPARTMENT.get(
            department_id,
            ["No default boundary guidance recorded for this seed."],
        ),
        "evidence_status": {
            "promotion_ready": False,
            "completed_cycles": 0,
            "evidence_completion_rate": 0.0,
            "human_signoff": None,
            "note": "Bootstrap seed extracted from repo-global demo config.",
        },
        "source_snapshot": {
            "company_config": "org/company.yaml",
            "skills_config": "org/skills.yaml",
            "repo_root": ".",
            "generated_at_utc": _export_timestamp(),
        },
    }


def _rename_seed_identifier(base_department_id: str, source_department_id: str, identifier: str) -> str:
    if identifier.startswith(f"{base_department_id}-"):
        return identifier.replace(f"{base_department_id}-", f"{source_department_id}-", 1)
    return f"{source_department_id}-{identifier}"


def _build_synthetic_seed_package(
    *,
    family_id: str,
    base_department: dict[str, Any],
    base_department_skills: list[dict[str, Any]],
) -> dict[str, Any]:
    spec = SYNTHETIC_FAMILY_BOOTSTRAP[family_id]
    base_department_id = str(spec["base_department_id"])
    source_department_id = str(spec["source_department_id"])
    owner = _rename_seed_identifier(base_department_id, source_department_id, str(base_department.get("owner", "")))
    agents = [
        _rename_seed_identifier(base_department_id, source_department_id, str(agent))
        for agent in base_department.get("agents", [])
    ]
    skill_rows: list[dict[str, Any]] = []
    for row in base_department_skills:
        if not isinstance(row, dict):
            continue
        renamed_skill_id = _rename_seed_identifier(base_department_id, source_department_id, str(row.get("id", "")))
        skill_rows.append(
            {
                **dict(row),
                "id": renamed_skill_id,
                "department": source_department_id,
                "command": f"/{renamed_skill_id}",
                "default_agents": [
                    _rename_seed_identifier(base_department_id, source_department_id, str(agent))
                    for agent in row.get("default_agents", [])
                ],
                "handoff_chain": [
                    _rename_seed_identifier(base_department_id, source_department_id, str(agent))
                    for agent in row.get("handoff_chain", [])
                ],
                "escalation_path": [
                    _rename_seed_identifier(base_department_id, source_department_id, str(agent))
                    for agent in row.get("escalation_path", [])
                ],
            }
        )
    phase_counts = Counter(str(skill.get("phase", "")) for skill in skill_rows)
    return {
        "reference_id": f"{source_department_id}-provisional-seed",
        "reference_level": "provisional_reference",
        "source_department_id": source_department_id,
        "source_department_name": spec["source_department_name"],
        "proposed_family": family_id,
        "owner": owner,
        "agents": agents,
        "department_snapshot": {
            "id": source_department_id,
            "name": spec["source_department_name"],
            "owner": owner,
            "agents": agents,
        },
        "skills": skill_rows,
        "skill_catalog": {"skills": skill_rows},
        "phase_counts": dict(sorted(phase_counts.items())),
        "interfaces": base_department.get("interfaces", {}),
        "goals": list(base_department.get("goals", [])),
        "applicability_boundaries": list(spec["applicability_boundaries"]),
        "evidence_status": {
            "promotion_ready": False,
            "completed_cycles": 0,
            "evidence_completion_rate": 0.0,
            "human_signoff": None,
            "note": f"Bootstrap seed derived from the {base_department_id} demo config for {family_id}.",
        },
        "source_snapshot": {
            "company_config": "org/company.yaml",
            "skills_config": "org/skills.yaml",
            "repo_root": ".",
            "generated_at_utc": _export_timestamp(),
            "base_department_id": base_department_id,
        },
    }


def build_migration_audit(
    *,
    root: Path,
    company_cfg: dict[str, Any],
    skills_cfg: dict[str, Any],
) -> dict[str, Any]:
    departments = [row for row in company_cfg.get("departments", []) if isinstance(row, dict)]
    skill_rows = [row for row in skills_cfg.get("skills", []) if isinstance(row, dict)]
    phase_counts = Counter(str(skill.get("phase", "")) for skill in skill_rows)
    department_skill_counts = Counter(str(skill.get("department", "")) for skill in skill_rows)
    scan = _source_scan(root)
    migration_map = _collect_runtime_migration_map(root)

    current_demos: list[dict[str, Any]] = []
    for department in departments:
        department_id = str(department.get("id", ""))
        if not department_id:
            continue
        current_demos.append(
            {
                "department_id": department_id,
                "department_name": department.get("name"),
                "owner": department.get("owner"),
                "agent_count": len(department.get("agents", [])),
                "skill_count": len(department.get("skills", [])),
                "proposed_family": FAMILY_BY_DEPARTMENT.get(department_id, "custom_family"),
                "reference_seed_level": "provisional_reference",
                "migration_boundaries": BOUNDARIES_BY_DEPARTMENT.get(
                    department_id,
                    ["No default boundary guidance recorded for this seed."],
                ),
            }
        )

    return {
        "generated_at_utc": _export_timestamp(),
        "repo_root": ".",
        "company_name": company_cfg.get("company", {}).get("name"),
        "global_config_files": ["org/company.yaml", "org/skills.yaml"],
        "current_department_ids": [demo["department_id"] for demo in current_demos],
        "shared_production_roots": [
            "production/session-logs",
            "production/session-state",
            "production/session-transcripts",
            "production/session-outputs",
            "production/companies",
            "production/platform-bootstrap",
        ],
        "current_demos": current_demos,
        "skill_phase_counts": dict(sorted(phase_counts.items())),
        "skill_counts_by_department": dict(sorted(department_skill_counts.items())),
        "migration_map": migration_map,
        "runtime_findings": scan,
        "migration_recommendations": [
            "Lift current departments into provisional reference seeds before introducing family-driven generation.",
            "Replace repo-global company and skills config with instance-scoped state only after an adapter path exists.",
            "Treat drama as the current narrative-content seed and preserve that provenance when the family model broadens beyond the current label.",
        ],
    }


def write_migration_audit(
    *,
    root: Path,
    company_cfg: dict[str, Any],
    skills_cfg: dict[str, Any],
    output_path: Path | None = None,
) -> Path:
    target = output_path or (root / DEFAULT_AUDIT_FILE)
    payload = build_migration_audit(root=root, company_cfg=company_cfg, skills_cfg=skills_cfg)
    return _write_json(target, payload)


def build_reference_seed_packages(
    *,
    root: Path,
    company_cfg: dict[str, Any],
    skills_cfg: dict[str, Any],
) -> list[dict[str, Any]]:
    by_department = _skill_rows_by_department(skills_cfg)
    departments_by_id = {
        str(department.get("id", "")): department
        for department in company_cfg.get("departments", [])
        if isinstance(department, dict) and str(department.get("id", "")).strip()
    }
    packages: list[dict[str, Any]] = []
    for department_id, department in departments_by_id.items():
        packages.append(
            _build_seed_package(
                department=department,
                department_skills=by_department.get(department_id, []),
            )
        )
    for family_id, spec in SYNTHETIC_FAMILY_BOOTSTRAP.items():
        base_department_id = str(spec["base_department_id"])
        base_department = departments_by_id.get(base_department_id)
        if base_department is None:
            continue
        packages.append(
            _build_synthetic_seed_package(
                family_id=family_id,
                base_department=base_department,
                base_department_skills=by_department.get(base_department_id, []),
            )
        )
    return packages


def write_reference_seed_packages(
    *,
    root: Path,
    company_cfg: dict[str, Any],
    skills_cfg: dict[str, Any],
    output_dir: Path | None = None,
) -> list[Path]:
    target_dir = output_dir or (root / DEFAULT_REFERENCE_SEED_DIR)
    target_dir.mkdir(parents=True, exist_ok=True)
    packages = build_reference_seed_packages(root=root, company_cfg=company_cfg, skills_cfg=skills_cfg)
    written: list[Path] = []
    index_payload = {
        "generated_at_utc": _export_timestamp(),
        "reference_level": "provisional_reference",
        "packages": [],
    }
    for package in packages:
        department_id = str(package["source_department_id"])
        package_path = target_dir / department_id / "reference-package.json"
        _write_json(package_path, package)
        written.append(package_path)
        index_payload["packages"].append(
            {
                "department_id": department_id,
                "reference_id": package["reference_id"],
                "proposed_family": package["proposed_family"],
                "path": package_path.relative_to(target_dir).as_posix(),
            }
        )
    index_path = target_dir / "index.json"
    _write_json(index_path, index_payload)
    written.append(index_path)
    return written


def write_reference_fixtures(
    *,
    root: Path,
    company_cfg: dict[str, Any],
    skills_cfg: dict[str, Any],
    output_dir: Path | None = None,
) -> list[Path]:
    target_dir = output_dir or (root / DEFAULT_REFERENCE_FIXTURE_DIR)
    target_dir.mkdir(parents=True, exist_ok=True)
    packages = build_reference_seed_packages(root=root, company_cfg=company_cfg, skills_cfg=skills_cfg)
    by_department = _skill_rows_by_department(skills_cfg)
    written: list[Path] = []
    index_payload = {"generated_at_utc": _export_timestamp(), "fixtures": []}

    for department in company_cfg.get("departments", []):
        if not isinstance(department, dict):
            continue
        department_id = str(department.get("id", ""))
        if not department_id:
            continue
        fixture_root = target_dir / department_id
        package = next(item for item in packages if item["source_department_id"] == department_id)
        skill_rows = by_department.get(department_id, [])
        skeleton_root = fixture_root / "instance-root-skeleton"
        sample_root = fixture_root / "sample-inputs"

        for rel_dir in INSTANCE_SKELETON_DIRS:
            (skeleton_root / rel_dir).mkdir(parents=True, exist_ok=True)

        sample_brief = {
            "seed_id": package["reference_id"],
            "department_id": department_id,
            "requested_family": package["proposed_family"],
            "brief": f"Bootstrap a company using the current {department_id} demo as a provisional reference seed.",
            "constraints": {
                "deterministic_seed": 0,
                "reuse_level": "provisional_reference",
                "source_configs": ["org/company.yaml", "org/skills.yaml"],
            },
        }
        expected_output = {
            "fixture_root": fixture_root.relative_to(target_dir).as_posix(),
            "required_files": [
                "seed-metadata.json",
                "department-snapshot.json",
                "skills-catalog.json",
                "sample-inputs/company-brief.json",
                "expected-output-manifest.json",
            ],
            "required_dirs": [f"instance-root-skeleton/{rel_dir}" for rel_dir in INSTANCE_SKELETON_DIRS],
        }
        manifest = {
            "fixture_id": f"{department_id}-fixture",
            "seed_reference_id": package["reference_id"],
            "department_id": department_id,
            "proposed_family": package["proposed_family"],
            "generated_at_utc": _export_timestamp(),
            "skill_count": len(skill_rows),
            "phase_counts": package["phase_counts"],
        }

        written.extend(
            [
                _write_json(fixture_root / "seed-metadata.json", package),
                _write_json(fixture_root / "department-snapshot.json", department),
                _write_json(fixture_root / "skills-catalog.json", {"skills": skill_rows}),
                _write_json(sample_root / "company-brief.json", sample_brief),
                _write_json(fixture_root / "expected-output-manifest.json", expected_output),
                _write_json(fixture_root / "fixture-manifest.json", manifest),
            ]
        )

        index_payload["fixtures"].append(
            {
                "department_id": department_id,
                "fixture_id": manifest["fixture_id"],
                "path": fixture_root.relative_to(target_dir).as_posix(),
            }
        )

    written.append(_write_json(target_dir / "index.json", index_payload))
    return written
