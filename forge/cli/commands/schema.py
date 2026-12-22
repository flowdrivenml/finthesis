"""Declarative canonical schemas, profiles and custom canonical normalization."""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any, cast

from forge.canonical import merge as merge_service
from forge.canonical import service, workflow
from forge.canonical.engine import read_schema_file
from forge.canonical.profiles import read_profile_file
from forge.cli.environment import add_database_options
from forge.historical.archives.storage.files import disk
from forge.shared.errors import FinThesisError
from forge.shared.paths import ProjectPaths
from forge.startup.context import ApplicationContext


class SchemaDiagnostics(FinThesisError):
    """Validation failure carrying structured Engine issues."""

    def __init__(self, message: str, issues: list[dict[str, object]]) -> None:
        super().__init__(message)
        self.issues = issues


def _output(
    args: argparse.Namespace, context: ApplicationContext, value: object, text: str
) -> None:
    if args.as_json:
        print(json.dumps(value, indent=2, default=str, ensure_ascii=False))
    else:
        context.console.print(text)


def configure(parser: argparse.ArgumentParser) -> None:
    actions = parser.add_subparsers(dest="schema_action", required=True)

    child = actions.add_parser("list", help="List built-in and installed canonical schemas.")
    child.add_argument("--custom", action="store_true", help="Only user-defined schemas.")
    child.add_argument("--builtin", action="store_true", help="Only built-in schemas.")
    child.set_defaults(service_handler=run)

    child = actions.add_parser("show", help="Show a canonical schema definition.")
    child.add_argument("reference", help="Schema reference: '<id>' or '<id>@<version>'.")
    child.set_defaults(service_handler=run)

    child = actions.add_parser("new", help="Write a starting canonical schema TOML template.")
    child.add_argument("schema_id")
    child.add_argument("--version", type=int, default=1)
    child.add_argument("--output", type=Path)
    child.set_defaults(service_handler=run)

    child = actions.add_parser("validate", help="Validate a canonical schema TOML file.")
    child.add_argument("--file", type=Path, required=True)
    child.set_defaults(service_handler=run)

    child = actions.add_parser("register", help="Validate and install a canonical schema file.")
    child.add_argument("--file", type=Path, required=True)
    add_database_options(child)
    child.set_defaults(service_handler=run)

    child = actions.add_parser("versions", help="List installed versions of one schema.")
    child.add_argument("schema_id")
    child.set_defaults(service_handler=run)

    child = actions.add_parser(
        "inspect", help="Inspect a schema's physical columns and fingerprint."
    )
    child.add_argument("reference")
    child.set_defaults(service_handler=run)

    child = actions.add_parser("export", help="Export an installed schema definition as TOML.")
    child.add_argument("reference")
    child.add_argument("--output", type=Path)
    child.set_defaults(service_handler=run)

    child = actions.add_parser(
        "duplicate", help="Derive a new schema document from an installed one."
    )
    child.add_argument("reference")
    child.add_argument("new_id")
    child.add_argument("--version", type=int, required=True)
    child.add_argument("--output", type=Path)
    child.set_defaults(service_handler=run)

    profiles = actions.add_parser("profile", help="Manage custom normalization profiles.")
    profile_actions = profiles.add_subparsers(dest="profile_action", required=True)
    child = profile_actions.add_parser("list", help="List installed custom profiles.")
    child.set_defaults(service_handler=run)
    child = profile_actions.add_parser("show", help="Show one custom profile.")
    child.add_argument("profile_id")
    child.set_defaults(service_handler=run)
    child = profile_actions.add_parser("new", help="Write a starting custom profile TOML template.")
    child.add_argument("profile_id")
    child.add_argument("--output", type=Path)
    child.set_defaults(service_handler=run)
    child = profile_actions.add_parser(
        "validate", help="Compile a custom profile against its schema."
    )
    child.add_argument("--file", type=Path, required=True)
    child.set_defaults(service_handler=run)
    child = profile_actions.add_parser("register", help="Validate and install a custom profile.")
    child.add_argument("--file", type=Path, required=True)
    child.set_defaults(service_handler=run)

    recordings = actions.add_parser("recording", help="Register user-provided recordings.")
    recording_actions = recordings.add_subparsers(dest="recording_action", required=True)
    child = recording_actions.add_parser("list", help="List registered recordings.")
    add_database_options(child)
    child.set_defaults(service_handler=run)
    child = recording_actions.add_parser(
        "inspect",
        help="Inspect a recording through the Engine without registering it.",
    )
    child.add_argument("--file", type=Path, required=True)
    child.add_argument("--format", choices=("csv", "jsonl"), required=True)
    child.add_argument("--container", choices=("plain", "gzip", "zip", "tar_gzip"), default="plain")
    child.add_argument("--member", help="Exact archive member name.")
    child.add_argument("--header", action=argparse.BooleanOptionalAction, default=None)
    child.add_argument("--delimiter")
    child.set_defaults(service_handler=run)
    child = recording_actions.add_parser(
        "register", help="Register a recording from the raw store."
    )
    child.add_argument("--file", type=Path, required=True)
    child.add_argument("--instrument", type=int, required=True, help="Catalogue instrument ID.")
    child.add_argument("--format", choices=("csv", "jsonl"), required=True)
    child.add_argument("--container", choices=("plain", "gzip", "zip", "tar_gzip"), default="plain")
    child.add_argument("--member", help="Exact archive member name.")
    child.add_argument("--header", action=argparse.BooleanOptionalAction, default=None)
    child.add_argument("--delimiter")
    child.add_argument("--description")
    add_database_options(child)
    child.set_defaults(service_handler=run)

    normalize = actions.add_parser("normalize", help="Normalize a recording into a custom schema.")
    normalize_actions = normalize.add_subparsers(dest="normalize_action", required=True)
    child = normalize_actions.add_parser("prepare", help="Compile and inspect a pinned job.")
    _add_job_arguments(child)
    child.add_argument("--save", type=Path, required=True, help="Write the prepared job JSON.")
    child.set_defaults(service_handler=run)
    child = normalize_actions.add_parser("execute", help="Execute a prepared job and register it.")
    child.add_argument("--plan", type=Path, required=True, help="Prepared job JSON file.")
    add_database_options(child)
    child.set_defaults(service_handler=run)
    child = normalize_actions.add_parser("run", help="Prepare and execute in one step.")
    _add_job_arguments(child)
    add_database_options(child)
    child.set_defaults(service_handler=run)
    child = normalize_actions.add_parser(
        "recover", help="Register a committed publication from retained Engine evidence."
    )
    child.add_argument("--plan", type=Path, required=True, help="Prepared job JSON file.")
    add_database_options(child)
    child.set_defaults(service_handler=run)

    merge = actions.add_parser("merge", help="Merge compatible custom canonical datasets.")
    merge_actions = merge.add_subparsers(dest="merge_action", required=True)
    for merge_action in ("prepare", "run"):
        child = merge_actions.add_parser(
            merge_action, help=f"{merge_action.title()} a homogeneous canonical merge."
        )
        child.add_argument(
            "--dataset",
            dest="datasets",
            type=int,
            action="append",
            required=True,
            help="Registered custom publication dataset ID. Repeat for each input.",
        )
        child.add_argument("--job-id", type=int)
        child.add_argument("--dataset-id", type=int)
        child.add_argument("--dataset-name")
        child.add_argument("--namespace", default="local")
        if merge_action == "prepare":
            child.add_argument("--save", type=Path, required=True)
        add_database_options(child)
        child.set_defaults(service_handler=run)
    child = merge_actions.add_parser("execute", help="Execute a prepared merge document.")
    child.add_argument("--plan", type=Path, required=True)
    add_database_options(child)
    child.set_defaults(service_handler=run)
    child = merge_actions.add_parser(
        "recover", help="Register a committed merge from retained Engine evidence."
    )
    child.add_argument("--plan", type=Path, required=True)
    add_database_options(child)
    child.set_defaults(service_handler=run)

    child = actions.add_parser("datasets", help="Browse registered custom canonical publications.")
    child.add_argument("--schema", dest="schema_id")
    child.add_argument("--schema-version", type=int)
    child.add_argument("--fingerprint", dest="schema_fingerprint")
    child.add_argument("--instrument", type=int)
    child.add_argument("--exchange")
    child.add_argument("--profile")
    child.add_argument("--operation", choices=("normalize", "merge"))
    child.add_argument("--start", help="Start of the half-open interval (ns or ISO 8601).")
    child.add_argument("--end", help="End of the half-open interval (ns or ISO 8601).")
    child.add_argument("--lineage", action="store_true", help="Include merge input lineage.")
    add_database_options(child)
    child.set_defaults(service_handler=run)


def _add_job_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--profile", required=True, help="Installed custom profile ID.")
    parser.add_argument("--recording", type=int, required=True, help="Registered recording ID.")
    parser.add_argument(
        "--job-id",
        type=int,
        help="Optional internal job ID; allocated automatically when omitted.",
    )
    parser.add_argument(
        "--dataset-id",
        type=int,
        help="Optional internal dataset ID; allocated automatically when omitted.",
    )
    parser.add_argument("--dataset-name")
    parser.add_argument("--namespace", default="local")
    parser.add_argument("--stream-id")


def _resolve_candidate(paths: ProjectPaths, path: Path) -> Path:
    candidate = Path(path).expanduser()
    return (
        (paths.root / candidate).resolve() if not candidate.is_absolute() else candidate.resolve()
    )


def _prepared_document(prepared: dict[str, Any]) -> dict[str, Any]:
    document = {
        "schema_version": 1,
        "kind": "canonical_custom_prepared_job",
        "job_sha256": prepared["job_sha256"],
        "job": prepared["job"],
        "schema": prepared["schema"],
        "profile": prepared["profile"],
        "recording": prepared["recording"],
        "instrument": prepared["instrument"],
        "stream": prepared["stream"],
        "output": prepared["output"],
        "plan": prepared["plan"],
        "header_check": prepared.get("header_check", {}),
    }
    return document


def _prepared_merge_document(prepared: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "kind": "canonical_custom_prepared_merge",
        "merge_sha256": prepared["merge_sha256"],
        "merge": prepared["merge"],
        "schema": prepared["schema"],
        "inputs": prepared["inputs"],
        "output": prepared["output"],
    }


def _load_prepared(path: Path, *, kind: str = "canonical_custom_prepared_job") -> dict[str, Any]:
    if not path.is_file():
        raise FinThesisError(f"Prepared canonical document is unavailable: {path}")
    raw: object = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise FinThesisError(f"Not a prepared canonical document: {path}")
    document = cast(dict[str, Any], raw)
    if document.get("kind") != kind:
        raise FinThesisError(f"Expected a {kind} document: {path}")
    return document


def run(args: argparse.Namespace, context: ApplicationContext) -> int:
    paths = context.paths
    try:
        value, text = _dispatch(args, paths)
    except SchemaDiagnostics as error:
        if args.as_json:
            print(
                json.dumps(
                    {
                        "schema_version": 1,
                        "valid": False,
                        "error": {"message": str(error)},
                        "issues": error.issues,
                    },
                    indent=2,
                )
            )
        else:
            context.error_console.print("INVALID canonical schema", style="ft.failure")
            for issue in error.issues:
                context.error_console.print(f"  {issue.get('message')} ({issue.get('code')})")
        return 1
    except (FinThesisError, OSError, ValueError, json.JSONDecodeError) as error:
        if args.as_json:
            print(json.dumps({"schema_version": 1, "error": {"message": str(error)}}))
        else:
            context.error_console.print(
                f"Canonical schema command failed: {error}", style="ft.failure"
            )
        return 2
    _output(args, context, value, text)
    return 0


def _dispatch(args: argparse.Namespace, paths: ProjectPaths) -> tuple[object, str]:
    action = cast(str, args.schema_action)
    if action == "list":
        return _list_schemas(args, paths)
    if action == "show":
        return _show_schema(args, paths)
    if action == "new":
        text = service.new_template(args.schema_id, args.version)
        return _write_or_print(args.output, text, f"{args.schema_id}@{args.version}")
    if action == "validate":
        return _validate_schema_file(paths, args.file)
    if action == "register":
        return _register_schema(paths, args.file)
    if action == "versions":
        return _versions(paths, args.schema_id)
    if action == "inspect":
        return _inspect(paths, args.reference)
    if action == "export":
        text = service.export_schema(paths, args.reference)
        return _write_or_print(args.output, text, args.reference)
    if action == "duplicate":
        source = service.find_installed(paths, *service.split_reference(args.reference))
        text = service.duplicate_schema(source.definition, args.new_id, args.version)
        validation = service.validate_schema_text(paths, text)
        if not validation.valid:
            details = "; ".join(issue.render() for issue in validation.issues)
            raise FinThesisError(f"Duplicated schema is invalid: {details}")
        return _write_or_print(args.output, text, f"{args.new_id}@{args.version}")
    if action == "profile":
        return _profile(args, paths)
    if action == "recording":
        return asyncio.run(_recording(args, paths))
    if action == "normalize":
        return asyncio.run(_normalize(args, paths))
    if action == "merge":
        return asyncio.run(_merge(args, paths))
    if action == "datasets":
        return asyncio.run(_datasets(args, paths))
    raise FinThesisError(f"Unknown canonical schema action: {action}")


def _write_or_print(output: Path | None, text: str, subject: str) -> tuple[object, str]:
    if output is None:
        return {"schema_version": 1, "kind": "canonical_document", "content": text}, text
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text, encoding="utf-8")
    return (
        {
            "schema_version": 1,
            "kind": "canonical_document",
            "path": str(output),
            "subject": subject,
        },
        f"Wrote {subject} to {output}",
    )


def _list_schemas(args: argparse.Namespace, paths: ProjectPaths) -> tuple[object, str]:
    if args.custom and args.builtin:
        raise FinThesisError("Choose either --custom or --builtin, not both.")
    entries: list[dict[str, object]] = []
    if not args.custom:
        entries.extend(item.as_dict() for item in service.builtin_schemas())
    if not args.builtin:
        entries.extend(item.as_dict() for item in service.installed_schemas(paths))
    lines = [
        f"{entry['reference']:<32} {'builtin' if entry['builtin'] else 'custom ':7} "
        f"{str(entry.get('fingerprint') or '-'):<64} {entry.get('description') or ''}"
        for entry in entries
    ]
    return {"schema_version": 1, "schemas": entries}, "\n".join(lines) or "No canonical schemas."


def _show_schema(args: argparse.Namespace, paths: ProjectPaths) -> tuple[object, str]:
    schema_id, version = service.split_reference(args.reference)
    builtin = service.builtin_schema(schema_id)
    if builtin is not None and version in (None, 1):
        lines = [
            f"{builtin.id}@{builtin.version} (built-in, read-only)",
            builtin.description,
            "Fields:",
            *(
                f"  {field['name']}: {field['type']} (nullable={field['nullable']})"
                for field in builtin.fields
            ),
        ]
        return builtin.as_dict(), "\n".join(lines)
    installed = service.find_installed(paths, schema_id, version)
    payload = installed.as_dict(include_definition=True)
    return payload, installed.definition


def _validate_schema_file(paths: ProjectPaths, path: Path) -> tuple[object, str]:
    text = read_schema_file(path)
    validation = service.validate_schema_text(paths, text)
    if not validation.valid or validation.schema_summary is None:
        raise SchemaDiagnostics(
            "; ".join(issue.render() for issue in validation.issues)
            or f"{path}: invalid canonical schema",
            [issue.model_dump() for issue in validation.issues],
        )
    summary = validation.schema_summary
    lines = [
        f"VALID {summary.reference}",
        f"fingerprint: {summary.fingerprint}",
        f"fields: {summary.field_count}",
        *(
            f"  {field.name}: {field.column_type} (nullable={field.nullable})"
            for field in summary.fields
        ),
    ]
    payload = {
        "schema_version": 1,
        "valid": True,
        "path": str(path),
        "schema": summary.model_dump(),
        "document": validation.document,
    }
    return payload, "\n".join(lines)


def _register_schema(paths: ProjectPaths, path: Path) -> tuple[object, str]:
    text = read_schema_file(path)
    result = asyncio.run(service.register_schema(paths, text))
    return result, (
        f"{result['publication'].title()} {result['reference']} "
        f"fingerprint {result['fingerprint']}\n{result['location']}"
    )


def _versions(paths: ProjectPaths, schema_id: str) -> tuple[object, str]:
    versions = [item.as_dict() for item in service.installed_schemas(paths) if item.id == schema_id]
    if not versions and service.builtin_schema(schema_id) is None:
        raise FinThesisError(f"Unknown canonical schema '{schema_id}'.")
    lines = [
        f"{entry['reference']:<24} {entry['fingerprint']} {entry.get('location') or 'built-in'}"
        for entry in versions
    ]
    return (
        {"schema_version": 1, "schema_id": schema_id, "versions": versions},
        "\n".join(lines) or f"{schema_id} is a read-only built-in schema.",
    )


def _inspect(paths: ProjectPaths, reference: str) -> tuple[object, str]:
    schema_id, version = service.split_reference(reference)
    builtin = service.builtin_schema(schema_id)
    if builtin is not None and version in (None, 1):
        payload = builtin.as_dict()
        return payload, json.dumps(payload, indent=2)
    installed = service.find_installed(paths, schema_id, version)
    payload = {
        "schema_version": 1,
        "kind": "canonical_schema_inspection",
        "schema": installed.summary.model_dump(),
        "fingerprint": installed.fingerprint,
        "location": installed.location,
        "definition_sha256": installed.definition_sha256,
        "document": installed.document,
    }
    lines = [
        f"{installed.id}@{installed.version}",
        f"fingerprint: {installed.fingerprint}",
        f"definition:  {installed.location}",
        f"columns:     {', '.join(column.name + ':' + column.type for column in installed.summary.columns)}",
    ]
    return payload, "\n".join(lines)


def _profile(args: argparse.Namespace, paths: ProjectPaths) -> tuple[object, str]:
    action = cast(str, args.profile_action)
    if action == "list":
        entries = service.installed_profiles(paths)
        lines = [
            f"{entry['id']:<52} {entry['schema_id']}@{entry['schema_version']} {entry['location']}"
            for entry in entries
        ]
        return {"schema_version": 1, "profiles": entries}, "\n".join(lines) or "No custom profiles."
    if action == "show":
        entry = service.find_profile(paths, args.profile_id)
        return (
            {"schema_version": 1, "profile": entry["id"], "definition": entry["definition"]},
            Path(entry["location"]).read_text(encoding="utf-8"),
        )
    if action == "new":
        match = service.PROFILE_ID.fullmatch(args.profile_id)
        if match is None:
            raise FinThesisError(
                "Profile ID must be exchange.instrument_type.market_category.<canonical_schema>."
            )
        exchange, instrument, market, schema_id = match.groups()
        text = service.new_profile_template(
            schema_id=schema_id,
            exchange=exchange,
            instrument_type=instrument,
            market_category=market,
        )
        return _write_or_print(args.output, text, args.profile_id)
    if action == "validate":
        text = read_profile_file(args.file)
        validation = service.validate_custom_profile(paths, text)
        lines = [
            f"VALID {validation['id']}",
            f"fingerprint: {validation['fingerprint']}",
            f"schema: {validation['schema_id']}@{validation['schema_version']} "
            f"({validation['schema_fingerprint']})",
        ]
        return validation, "\n".join(lines)
    if action == "register":
        text = read_profile_file(args.file)
        result = service.register_custom_profile(paths, text)
        return result, (
            f"{result['publication'].title()} {result['id']} fingerprint {result['fingerprint']}\n"
            f"{result['location']}"
        )
    raise FinThesisError(f"Unknown profile action: {action}")


async def _recording(args: argparse.Namespace, paths: ProjectPaths) -> tuple[object, str]:
    action = cast(str, args.recording_action)
    if action == "list":
        entries = await workflow.recordings(paths)
        lines = [
            f"{entry['id']:>4} {entry['format']:<5} {entry['container']:<8} "
            f"{entry['relative_path']} sha256={entry['sha256'][:12]}"
            for entry in entries
        ]
        return {"schema_version": 1, "recordings": entries}, "\n".join(lines) or "No recordings."
    if action == "inspect":
        candidate = await disk(_resolve_candidate, paths, args.file)
        evidence = await disk(
            workflow.inspect_recording_with_engine,
            paths,
            candidate,
            format=args.format,
            container=args.container,
            member=args.member,
            header=args.header,
            delimiter=args.delimiter,
        )
        lines = [
            f"{evidence['path']}",
            f"sha256: {evidence['sha256']}",
            f"size:   {evidence['size_bytes']} bytes",
            f"format: {evidence['format']} ({evidence['container']})",
            f"columns: {', '.join(evidence['columns']) or '(none sampled)'}",
        ]
        return {"schema_version": 1, "evidence": evidence}, "\n".join(lines)
    if action == "register":
        recording = await workflow.register_recording(
            paths,
            path=args.file,
            instrument_id=args.instrument,
            format=args.format,
            container=args.container,
            member=args.member,
            header=args.header,
            delimiter=args.delimiter,
            description=args.description,
        )
        return (
            {"schema_version": 1, "recording": recording.as_dict()},
            f"Registered recording {recording.id}: {recording.path} sha256={recording.sha256}",
        )
    raise FinThesisError(f"Unknown recording action: {action}")


async def _normalize(args: argparse.Namespace, paths: ProjectPaths) -> tuple[object, str]:
    action = cast(str, args.normalize_action)
    if action == "prepare":
        prepared = await workflow.prepare_job(
            paths,
            profile_id=args.profile,
            recording_id=args.recording,
            job_id=args.job_id,
            dataset_id=args.dataset_id,
            instrument_namespace=args.namespace,
            dataset_name=args.dataset_name,
            stream_id=args.stream_id,
        )
        document = _prepared_document(prepared)
        args.save.parent.mkdir(parents=True, exist_ok=True)
        args.save.write_text(json.dumps(document, indent=2), encoding="utf-8")
        summary = {
            "job_id": prepared["job"]["job_id"],
            "dataset_id": prepared["job"]["dataset_id"],
            "schema": prepared["schema"],
            "profile": prepared["profile"],
            "recording": prepared["recording"]["id"],
            "dataset_root": prepared["output"]["dataset_path"],
            "profile_fingerprint": prepared["profile"]["fingerprint"],
            "plan_columns": prepared["plan"]["columns"],
            "header_check": prepared.get("header_check", {}),
            "identities_allocated": prepared.get("identities_allocated", False),
            "saved": str(args.save),
        }
        return summary, (
            f"Prepared job {summary['job_id']} for {prepared['schema']['id']}@"
            f"{prepared['schema']['version']} -> {summary['dataset_root']}\n{args.save}"
        )
    if action == "execute":
        prepared = _load_prepared(args.plan)
        receipt = await workflow.execute_job(paths, prepared)
        return receipt, _receipt_text(receipt)
    if action == "run":
        prepared = await workflow.prepare_job(
            paths,
            profile_id=args.profile,
            recording_id=args.recording,
            job_id=args.job_id,
            dataset_id=args.dataset_id,
            instrument_namespace=args.namespace,
            dataset_name=args.dataset_name,
            stream_id=args.stream_id,
        )
        receipt = await workflow.execute_job(paths, prepared)
        return receipt, _receipt_text(receipt)
    if action == "recover":
        prepared = _load_prepared(args.plan)
        receipt = await workflow.recover_registration(paths, prepared)
        return receipt, _receipt_text(receipt)
    raise FinThesisError(f"Unknown normalize action: {action}")


def _receipt_text(receipt: dict[str, Any]) -> str:
    registration = receipt["registration"]
    return (
        f"Published {receipt['dataset_root']}\n"
        f"schema {receipt['schema']['id']}@{receipt['schema']['version']} "
        f"({receipt['schema']['fingerprint']})\n"
        f"profile {receipt['profile']['id']} ({receipt['profile']['fingerprint']})\n"
        f"rows {receipt['events_written']} files {receipt['files_written']} "
        f"integrity {receipt['integrity_status']}\n"
        f"registry dataset {registration['dataset_id']} ({registration['publication']})"
    )


async def _merge(args: argparse.Namespace, paths: ProjectPaths) -> tuple[object, str]:
    action = cast(str, args.merge_action)
    if action == "prepare":
        prepared = await merge_service.prepare_merge_job(
            paths,
            dataset_ids=list(args.datasets),
            job_id=args.job_id,
            dataset_id=args.dataset_id,
            instrument_namespace=args.namespace,
            dataset_name=args.dataset_name,
        )
        document = _prepared_merge_document(prepared)
        args.save.parent.mkdir(parents=True, exist_ok=True)
        args.save.write_text(json.dumps(document, indent=2), encoding="utf-8")
        summary = {
            "job_id": prepared["merge"]["job_id"],
            "dataset_id": prepared["merge"]["dataset_id"],
            "schema": prepared["schema"],
            "inputs": prepared["inputs"],
            "dataset_root": prepared["output"]["dataset_path"],
            "identities_allocated": prepared.get("identities_allocated", False),
            "saved": str(args.save),
        }
        return summary, (
            f"Prepared merge job {summary['job_id']} over {len(prepared['inputs'])} inputs "
            f"for {prepared['schema']['id']}@{prepared['schema']['version']} -> "
            f"{summary['dataset_root']}\n{args.save}"
        )
    if action == "execute":
        prepared = _load_prepared(args.plan, kind="canonical_custom_prepared_merge")
        receipt = await merge_service.execute_merge(paths, prepared)
        return receipt, _receipt_text(receipt)
    if action == "run":
        prepared = await merge_service.prepare_merge_job(
            paths,
            dataset_ids=list(args.datasets),
            job_id=args.job_id,
            dataset_id=args.dataset_id,
            instrument_namespace=args.namespace,
            dataset_name=args.dataset_name,
        )
        receipt = await merge_service.execute_merge(paths, prepared)
        return receipt, _receipt_text(receipt)
    if action == "recover":
        prepared = _load_prepared(args.plan, kind="canonical_custom_prepared_merge")
        receipt = await merge_service.recover_merge(paths, prepared)
        return receipt, _receipt_text(receipt)
    raise FinThesisError(f"Unknown merge action: {action}")


async def _datasets(args: argparse.Namespace, paths: ProjectPaths) -> tuple[object, str]:
    from forge.datasets.metadata import timestamp_ns

    start_ns = timestamp_ns(args.start) if args.start else None
    end_ns = timestamp_ns(args.end) if args.end else None
    from forge.canonical import publications as publication_service

    publications = await publication_service.find_publications(
        paths,
        schema_id=args.schema_id,
        schema_version=args.schema_version,
        schema_fingerprint=args.schema_fingerprint,
        instrument_id=args.instrument,
        exchange=args.exchange,
        profile_id=args.profile,
        operation=args.operation,
        start_ns=start_ns,
        end_ns=end_ns,
    )
    if args.lineage:
        for item in publications:
            item["merge_lineage"] = await publication_service.merge_lineage(
                paths, int(item["dataset_id"])
            )
    lines = [
        f"{item['dataset_id']:>4} {item['operation']:<9} {item['canonical_schema']['id']}@"
        f"{item['canonical_schema']['version']} rows={item['rows']} "
        f"files={item['files_written']} instrument={item['instrument_id']} "
        f"integrity={item['integrity_status']} {item['storage_root']}"
        for item in publications
    ]
    return (
        {"schema_version": 1, "publications": publications},
        "\n".join(lines) or "No custom canonical publications.",
    )
