"""Local-only CLI; no work is performed on import or --help."""

import argparse
import sys

from .common import ContractError, digest, encode_json, write_new
from .distribution import UniformPreferenceScorer, load_preference
from .export_contract import ExportLimits
from .exporter import FrozenFixtureSource, export_snapshot
from .bundle import load_bundle, validate_compatibility, validate_executable
from .offline import recommend, select_from_preference
from .runs import inspect_run, run_offline
from .registry import register_bundle
from .snapshot import load_snapshot


def main(argv=None):
    parser = argparse.ArgumentParser(description="Inpose offline recommendation tools (no database access)")
    commands = parser.add_subparsers(dest="command", required=True)
    validate = commands.add_parser("validate-snapshot", help="validate local manifest, checksums and rows")
    validate.add_argument("--snapshot", required=True, help="local snapshot manifest JSON")
    offline = commands.add_parser("recommend-offline", help="run the synthetic uniform feed baseline, not E0")
    offline.add_argument("--snapshot", required=True)
    offline.add_argument("--viewer-id", required=True)
    offline.add_argument("--limit", type=int, default=20)
    offline.add_argument("--bundle", help="optional local bundle; validates compatibility before running")
    bundle_command = commands.add_parser("validate-bundle", help="validate local artifacts and declared model contracts")
    bundle_command.add_argument("--bundle", required=True)
    bundle_command.add_argument("--snapshot", help="also check snapshot version/K/source compatibility")
    register = commands.add_parser("register-bundle", help="register an immutable local bundle and feature schema")
    register.add_argument("--bundle", required=True)
    register.add_argument("--registry-dir", required=True)
    run_command = commands.add_parser("run-offline", help="save a new immutable local run with its inputs and result")
    run_command.add_argument("--snapshot", required=True)
    run_command.add_argument("--bundle", required=True)
    run_command.add_argument("--viewer-id", required=True)
    run_command.add_argument("--limit", type=int, default=20)
    run_command.add_argument("--runs-dir", required=True)
    run_command.add_argument("--dependency-lock", required=True)
    run_command.add_argument("--run-id", help="unique name; defaults to a new UUID")
    show = commands.add_parser("inspect-run", help="read a run and verify all recorded artifact checksums")
    show.add_argument("--runs-dir", required=True)
    show.add_argument("--run-id", required=True)
    cache = commands.add_parser("export-cache-preview", help="bounded preview from existing trusted legacy cache; never queries DB")
    cache.add_argument("--ai-root", required=True)
    cache.add_argument("--output-dir", required=True)
    cache.add_argument("--as-of", required=True, help="explicit ISO timestamp with timezone")
    cache.add_argument("--cache-timezone", required=True, help="timezone of naive legacy timestamps")
    cache.add_argument("--viewer-id")
    cache.add_argument("--max-users", type=int, default=60)
    cache.add_argument("--trusted-cache", action="store_true")
    images = commands.add_parser("prepare-preview-images", help="explicit bounded CDN download for preview results")
    images.add_argument("--ai-root", required=True)
    images.add_argument("--snapshot", required=True)
    images.add_argument("--context", required=True)
    images.add_argument("--viewer-id", required=True)
    images.add_argument("--output-dir", required=True)
    images.add_argument("--max-images", type=int, default=60)
    images.add_argument("--trusted-cache", action="store_true")
    export = commands.add_parser("export-fixture", help="export a bounded frozen synthetic source into a new snapshot")
    export.add_argument("--source", required=True)
    export.add_argument("--output-dir", required=True)
    export.add_argument("--snapshot-id", required=True)
    export.add_argument("--cluster-version", required=True)
    export.add_argument("--k", type=int, required=True)
    export.add_argument("--window-start", required=True)
    export.add_argument("--cutoff", required=True)
    for option, default in ExportLimits().__dict__.items():
        export.add_argument("--" + option.replace("_", "-"), type=int, default=default)
    build_p = commands.add_parser("build-preference", help="write a full synthetic uniform preference p artifact")
    build_p.add_argument("--snapshot", required=True)
    build_p.add_argument("--viewer-id", required=True)
    build_p.add_argument("--output", required=True)
    select = commands.add_parser("select-feeds", help="select feeds from a compatible full preference p artifact")
    select.add_argument("--snapshot", required=True)
    select.add_argument("--preference", required=True)
    select.add_argument("--limit", type=int, default=20)
    select.add_argument("--output", help="also save result to a new file, refusing overwrite")
    for command, help_text in (("build-portfolios", "build full portfolio h distributions"),
                               ("recommend-profiles", "compare forward and reciprocal profile ranking"),
                               ("serve-dashboard", "serve local offline profile examples on loopback")):
        profile = commands.add_parser(command, help=help_text)
        profile.add_argument("--snapshot", required=True)
        profile.add_argument("--context", required=True, help="profile eligibility and explicit p states")
        if command == "serve-dashboard":
            profile.add_argument("--port", type=int, default=8765)
            profile.add_argument("--media", help="optional allowlist of local feed/profile image files")
        else:
            profile.add_argument("--output", help="save to a new file, refusing overwrite")
        if command == "recommend-profiles":
            profile.add_argument("--viewer-id", required=True)
            profile.add_argument("--limit", type=int, default=20)
    try:
        args = parser.parse_args(argv)
        if args.command == "prepare-preview-images":
            from .preview_images import prepare_images
            result = prepare_images(args.ai_root, args.snapshot, args.context, args.viewer_id,
                                    args.output_dir, args.trusted_cache, args.max_images)
        elif args.command == "export-cache-preview":
            from .cache_preview import export_cache_preview
            from contextlib import redirect_stdout
            with redirect_stdout(sys.stderr):
                result = export_cache_preview(args.ai_root, args.output_dir, args.as_of, args.cache_timezone,
                                              args.viewer_id, args.max_users, args.trusted_cache)
        elif args.command in ("build-portfolios", "recommend-profiles", "serve-dashboard"):
            from .profiles import PortfolioDistributionBuilder, ProfileRecommender, load_context
            snapshot = load_snapshot(args.snapshot)
            context, context_sha = load_context(args.context, snapshot)
            if args.command == "serve-dashboard":
                from .dashboard import serve
                serve(snapshot, context, context_sha, args.port, args.media)
                return 0
            if args.command == "build-portfolios":
                result = PortfolioDistributionBuilder().build(snapshot, context)
            else:
                result = ProfileRecommender(snapshot, context).recommend(args.viewer_id, args.limit)
            result["profileContextSha256"] = context_sha
            if args.output:
                write_new(args.output, encode_json(result))
        elif args.command == "export-fixture":
            limits = ExportLimits(**{key: getattr(args, key) for key in ExportLimits().__dict__})
            result = export_snapshot(FrozenFixtureSource(args.source), output_dir=args.output_dir,
                                     snapshot_id=args.snapshot_id, cluster_version=args.cluster_version, k=args.k,
                                     window_start=args.window_start, cutoff=args.cutoff, limits=limits)
        elif args.command == "build-preference":
            preference = UniformPreferenceScorer().score(load_snapshot(args.snapshot), args.viewer_id)
            raw = encode_json(preference)
            write_new(args.output, raw)
            result = {"preferencePath": args.output, "sha256": digest(raw), "preference": preference}
        elif args.command == "select-feeds":
            preference, sha = load_preference(args.preference)
            result = select_from_preference(load_snapshot(args.snapshot), preference, args.limit)
            result["preferenceSha256"] = sha
            if args.output:
                write_new(args.output, encode_json(result))
        elif args.command == "register-bundle":
            result = register_bundle(args.bundle, args.registry_dir)
        elif args.command == "run-offline":
            result = run_offline(snapshot_path=args.snapshot, bundle_path=args.bundle, viewer_id=args.viewer_id,
                                 limit=args.limit, runs_dir=args.runs_dir, dependency_lock=args.dependency_lock, run_id=args.run_id)
        elif args.command == "inspect-run":
            result = inspect_run(args.runs_dir, args.run_id)
        elif args.command == "validate-bundle":
            bundle = load_bundle(args.bundle)
            result = {"valid": True, **bundle.summary()}
            if args.snapshot:
                result["compatibility"] = validate_compatibility(bundle, load_snapshot(args.snapshot))
        else:
            snapshot = load_snapshot(args.snapshot)
            if args.command == "validate-snapshot":
                result = {"valid": True, **snapshot.summary()}
            else:
                bundle = load_bundle(args.bundle) if args.bundle else None
                if bundle:
                    compatibility = validate_compatibility(bundle, snapshot)
                    validate_executable(bundle)
                result = recommend(snapshot, args.viewer_id, args.limit)
                if bundle:
                    result.update(bundle=bundle.summary(), compatibility=compatibility)
        sys.stdout.write(encode_json(result).decode("utf-8"))
        return 0
    except (ContractError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
