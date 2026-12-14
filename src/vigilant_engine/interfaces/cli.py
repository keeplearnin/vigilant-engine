"""Command line for the idea-intake agent.

vigilant intake plan     idea -> reviewed backlog (backlog.md / backlog.json) in a run folder
vigilant intake publish  approved backlog -> Jira (dry run unless --apply)
vigilant intake verify   check the run's hash-chained event log
"""

from __future__ import annotations

import argparse
import getpass
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import TextIO

import anthropic
from pydantic import ValidationError

from ..evidence import EvidenceError, RunStore, digest
from ..intake import Backlog, BacklogPlanner, IdeaBrief, Limits, PlannerError, lint, service
from ..intake.prompts import DEFAULT_PROMPT_VERSION, PROMPTS
from ..intake.quality import has_errors
from ..integrations.jira import (
    JiraClient,
    JiraConfig,
    JiraError,
    JiraPublisher,
    PublishError,
    PublishOptions,
    PublishPlan,
)
from ..llm import ClaudeLLM, LLMError, StructuredLLM

EXIT_OK, EXIT_BLOCKED, EXIT_ERROR, EXIT_INTERRUPTED = 0, 2, 1, 130


def positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return number


def read_text_file(path: Path, what: str) -> str:
    """Read a UTF-8 text file, turning common mistakes into one clear sentence."""
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise UserFacingError(f"The {what} {path} was not found.") from None
    except IsADirectoryError:
        raise UserFacingError(f"The {what} {path} is a folder, not a file.") from None
    except UnicodeDecodeError:
        raise UserFacingError(
            f"The {what} {path} is not UTF-8 text. Save it as UTF-8 "
            "(plain text or Markdown) and try again."
        ) from None


class UserFacingError(Exception):
    """An input problem the user can fix; printed without a traceback."""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="vigilant", description="vigilant-engine command line")
    sub = parser.add_subparsers(dest="area", required=True)
    intake = sub.add_parser("intake", help="Turn an idea into Jira epics, features and stories")
    cmds = intake.add_subparsers(dest="command", required=True)

    plan = cmds.add_parser("plan", help="Draft and quality-check a backlog from an idea")
    src = plan.add_mutually_exclusive_group(required=True)
    src.add_argument("--idea", help="The idea as text")
    src.add_argument("--idea-file", type=Path, help="File containing the idea")
    plan.add_argument(
        "--context-file",
        type=Path,
        action="append",
        default=[],
        help="Background or standards file (repeatable; standards first). "
        "See docs/agents/context-guidelines.md",
    )
    plan.add_argument(
        "--interactive",
        action="store_true",
        help="Answer up to 5 clarifying questions before planning",
    )
    plan.add_argument("--runs-dir", type=Path, default=Path("runs"))
    plan.add_argument("--provider", choices=["anthropic", "bedrock"], default="anthropic")
    plan.add_argument("--model", default=None, help="Default: claude-opus-5-5")
    plan.add_argument("--aws-region", default=None, help="Bedrock region (or set AWS_REGION)")
    plan.add_argument("--effort", choices=["low", "medium", "high", "xhigh", "max"], default="high")
    plan.add_argument(
        "--prompt-version",
        choices=sorted(PROMPTS),
        default=DEFAULT_PROMPT_VERSION,
        help="System prompt version (for before/after comparisons)",
    )
    plan.add_argument("--max-epics", type=positive_int, default=Limits.max_epics)
    plan.add_argument(
        "--max-features-per-epic", type=positive_int, default=Limits.max_features_per_epic
    )
    plan.add_argument(
        "--max-stories-per-feature", type=positive_int, default=Limits.max_stories_per_feature
    )
    plan.add_argument("--max-total-issues", type=positive_int, default=Limits.max_total_issues)

    pub = cmds.add_parser("publish", help="Create the reviewed backlog in Jira")
    pub.add_argument("--run", type=Path, required=True, help="Run folder from 'intake plan'")
    pub.add_argument("--project", required=True, help="Jira project key, e.g. CLAIMS")
    pub.add_argument(
        "--apply",
        action="store_true",
        help="Create the issues. Without this flag nothing is written.",
    )
    pub.add_argument(
        "--yes", action="store_true", help="Skip the typed confirmation (requires --approver)"
    )
    pub.add_argument(
        "--approver",
        default=None,
        help="Name recorded as the approver (default: your OS user name)",
    )
    pub.add_argument(
        "--feature-mode",
        choices=["auto", "issue-type", "label"],
        default="auto",
        help="'label' when your project has no Feature issue type",
    )
    pub.add_argument("--epic-type", default="Epic")
    pub.add_argument("--feature-type", default="Feature")
    pub.add_argument("--story-type", default="Story")
    pub.add_argument(
        "--story-points-field",
        default=None,
        help="Custom field ID for story points, e.g. customfield_10016",
    )
    pub.add_argument("--label", action="append", default=[], help="Extra label (repeatable)")
    pub.add_argument("--max-issues", type=positive_int, default=150)

    imp = cmds.add_parser("import", help="Start a run from a backlog JSON written by a person")
    imp.add_argument("--backlog-file", type=Path, required=True)
    imp.add_argument("--runs-dir", type=Path, default=Path("runs"))

    ui = sub.add_parser("ui", help="Open the local web UI in your browser")
    ui.add_argument("--port", type=positive_int, default=8765)
    ui.add_argument("--runs-dir", type=Path, default=Path("runs"))
    ui.add_argument("--no-browser", action="store_true", help="Don't open a browser window")

    ver = cmds.add_parser("verify", help="Verify a run's event log")
    ver.add_argument("--run", type=Path, required=True)
    ver.add_argument(
        "--expect-head",
        default=None,
        help="A record hash taken from elsewhere (e.g. a Jira issue footer) that "
        "must still be in the log",
    )

    delivery = sub.add_parser("delivery", help="Turn a reviewed backlog into a delivery plan")
    delivery_cmds = delivery.add_subparsers(dest="command", required=True)
    dplan = delivery_cmds.add_parser("plan", help="Draft a plan for an intake run")
    dplan.add_argument("--run", type=Path, required=True)
    _model_flags(dplan)

    design = sub.add_parser("design", help="Bind a delivery plan to an architecture pattern")
    design_cmds = design.add_subparsers(dest="command", required=True)
    ddraft = design_cmds.add_parser("draft", help="Draft a design record")
    ddraft.add_argument("--run", type=Path, required=True)
    ddraft.add_argument("--pattern-file", type=Path, required=True)
    _model_flags(ddraft)

    develop = sub.add_parser("develop", help="Write product source from a reviewed design")
    develop_cmds = develop.add_subparsers(dest="command", required=True)
    dev = develop_cmds.add_parser("draft", help="Draft src/ and commit it on build")
    dev.add_argument("--run", type=Path, required=True)
    _model_flags(dev)

    test_agent = sub.add_parser("test", help="Write pytest from the acceptance criteria")
    test_cmds = test_agent.add_subparsers(dest="command", required=True)
    tdraft = test_cmds.add_parser("draft", help="Draft tests/ and commit them on build")
    tdraft.add_argument("--run", type=Path, required=True)
    _model_flags(tdraft)

    pipe = sub.add_parser("pipeline", help="Carry a backlog through to the prod branch")
    pipe_cmds = pipe.add_subparsers(dest="command", required=True)
    prun = pipe_cmds.add_parser("run", help="Apply reviewed files, verify, and promote")
    prun.add_argument("--backlog-file", type=Path, required=True)
    prun.add_argument("--plan-file", type=Path, required=True)
    prun.add_argument("--design-file", type=Path, required=True)
    prun.add_argument("--pattern-file", type=Path, required=True)
    prun.add_argument("--impl-dir", type=Path, required=True)
    prun.add_argument("--runs-dir", type=Path, default=Path("runs"))

    release = sub.add_parser("release", help="Approve a verified release, then move prod")
    release_cmds = release.add_subparsers(dest="command", required=True)
    rapprove = release_cmds.add_parser(
        "approve", help="Sign the verified commit as a release approver (not a run participant)"
    )
    rapprove.add_argument("--run", type=Path, required=True)
    rapprove.add_argument("--as", dest="approver", required=True, help="Release approver ID")
    keys = rapprove.add_mutually_exclusive_group(required=True)
    keys.add_argument("--key", type=Path, help="Ed25519 private key (PEM)")
    keys.add_argument(
        "--demo", action="store_true", help="Sign with the public demo key (not in a deployment)"
    )
    rpromote = release_cmds.add_parser("promote", help="Move prod if a valid approval covers it")
    rpromote.add_argument("--run", type=Path, required=True)
    return parser


def _model_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--provider", choices=["anthropic", "bedrock"], default="anthropic")
    parser.add_argument("--model", default=None)
    parser.add_argument("--aws-region", default=None)
    parser.add_argument(
        "--effort", choices=["low", "medium", "high", "xhigh", "max"], default="high"
    )


# --- plan --------------------------------------------------------------------------------


def cmd_plan(
    args: argparse.Namespace,
    *,
    llm: StructuredLLM | None = None,
    stdin: TextIO = sys.stdin,
    out: TextIO = sys.stdout,
) -> int:
    try:
        idea = args.idea if args.idea else read_text_file(args.idea_file, "idea file")
        context = "\n\n---\n\n".join(
            read_text_file(path, "context file").strip() for path in args.context_file
        )
    except UserFacingError as exc:
        print(str(exc), file=out)
        return EXIT_ERROR
    if not idea.strip():
        print("The idea is empty.", file=out)
        return EXIT_ERROR

    limits = Limits(
        args.max_epics,
        args.max_features_per_epic,
        args.max_stories_per_feature,
        args.max_total_issues,
    )
    if llm is None:
        try:  # before the run folder exists, so a bad setup leaves nothing behind
            llm = ClaudeLLM(provider=args.provider, model=args.model, aws_region=args.aws_region)
        except (LLMError, anthropic.AnthropicError) as exc:
            print(f"Cannot reach Claude: {exc}", file=out)
            return EXIT_ERROR
    store = RunStore(args.runs_dir)

    def save_attempt(attempt: int, backlog: Backlog, findings: list) -> None:
        # written immediately, so a later failure or Ctrl+C never loses a paid draft
        store.write_json(f"attempts/attempt-{attempt}.json", backlog.model_dump())

    planner = BacklogPlanner(
        llm,
        limits=limits,
        effort=args.effort,
        events=store.events,
        prompt_version=args.prompt_version,
        on_attempt=save_attempt,
    )
    brief = IdeaBrief(idea=idea, context=context)

    store.write_text("idea.md", idea)
    service.save_limits(store, limits)
    store.events.append(
        "run.started",
        actor=f"human:{getpass.getuser()}",
        payload={
            "idea_digest": digest(idea.encode()),
            "model": llm.model,
            "prompt_version": args.prompt_version,
            "context_digest": digest(context.encode()) if context else None,
            "limits": asdict(limits),
        },
    )
    print(f"Run {store.run_id}: planning with {llm.model}...", file=out)

    try:
        if args.interactive:
            questions = planner.clarify(brief).questions
            answers = []
            for i, q in enumerate(questions, 1):
                print(
                    f"\nQ{i}. {q.question}\n    Why: {q.why_it_matters}\n"
                    f"    Press Enter to accept: {q.default_assumption}",
                    file=out,
                )
                print("    > ", end="", file=out, flush=True)
                reply = stdin.readline().strip()
                answers.append((q.question, reply or f"(assumed) {q.default_assumption}"))
            brief = IdeaBrief(idea=idea, context=context, answers=answers)
            store.events.append(
                "intake.clarified", actor=f"human:{getpass.getuser()}", payload={"answers": answers}
            )
        result = planner.plan(brief)
    except KeyboardInterrupt:
        store.events.append(
            "run.failed",
            actor=f"human:{getpass.getuser()}",
            payload={"error": "interrupted", "kind": "KeyboardInterrupt"},
        )
        print(f"\nStopped. Any drafts received so far are in {store.path('attempts')}.", file=out)
        return EXIT_INTERRUPTED
    except (LLMError, PlannerError, anthropic.AnthropicError) as exc:
        message = service.claude_error_message(exc)
        store.events.append(
            "run.failed",
            actor="system:intake",
            payload={"error": message, "kind": type(exc).__name__},
        )
        print(f"Planning failed: {message}", file=out)
        print(f"Partial run kept for the record: {store.dir}", file=out)
        return EXIT_ERROR

    service.save_plan_outputs(store, brief, result)

    c = result.backlog.counts()
    print(
        f"\n{result.backlog.product_name}: {c['epics']} epics, {c['features']} features, "
        f"{c['stories']} stories, {c['story_points']} points "
        f"({result.attempts} attempt(s)).",
        file=out,
    )
    if result.chosen_attempt != result.attempts:
        print(
            f"Kept attempt {result.chosen_attempt}: it had the fewest quality-gate errors.",
            file=out,
        )
    if result.repair_error:
        print(f"Note: {result.repair_error}. The best draft so far was kept.", file=out)
    errors = [f for f in result.findings if f.severity == "error"]
    warnings = [f for f in result.findings if f.severity == "warning"]
    print(f"Quality gate: {len(errors)} error(s), {len(warnings)} warning(s).", file=out)
    print(f"Review: {store.path('backlog.md')}", file=out)
    print(f"Edit if needed: {store.path('backlog.json')}", file=out)
    if errors:
        print("Blocked: fix the errors in backlog.json, then run publish.", file=out)
        print(f"Evidence head: {store.events.head}", file=out)
        return EXIT_BLOCKED
    print(f"Next: vigilant intake publish --run {store.dir} --project <KEY>", file=out)
    print(f"Evidence head: {store.events.head}", file=out)
    return EXIT_OK


# --- publish -----------------------------------------------------------------------------


def cmd_publish(
    args: argparse.Namespace,
    *,
    client: JiraClient | None = None,
    stdin: TextIO = sys.stdin,
    out: TextIO = sys.stdout,
) -> int:
    if args.yes and not args.approver:
        print("--yes skips the typed confirmation, so name the approver with --approver.", file=out)
        return EXIT_ERROR
    try:
        store = RunStore.open(args.run)
        backlog, _limits, findings = service.load_backlog(store)
    except FileNotFoundError as exc:
        print(f"Not found: {exc.filename or exc}. Check the --run folder.", file=out)
        return EXIT_ERROR
    except (ValidationError, json.JSONDecodeError) as exc:
        print("backlog.json is not a valid backlog. Fix these problems and try again:", file=out)
        print(service.validation_summary(exc), file=out)
        return EXIT_BLOCKED
    if has_errors(findings):
        for f in findings:
            if f.severity == "error":
                print(f"  error {f.ref}: {f.message}", file=out)
        print("Blocked by the quality gate. Fix backlog.json and try again.", file=out)
        return EXIT_BLOCKED

    current = service.record_edit_if_changed(store, backlog, f"human:{getpass.getuser()}")

    owns_client = client is None
    if client is None:
        try:
            client = JiraClient(JiraConfig.from_env())
        except JiraError as exc:
            if args.apply:
                print(f"Cannot connect to Jira: {exc}", file=out)
                return EXIT_ERROR
            print(f"No Jira connection ({exc}). Showing an offline preview.", file=out)
    try:
        return _publish(args, store, backlog, current, client, stdin, out)
    finally:
        if owns_client and client is not None:
            client.close()


def _publish(
    args: argparse.Namespace,
    store: RunStore,
    backlog: Backlog,
    current: str,
    client: JiraClient | None,
    stdin: TextIO,
    out: TextIO,
) -> int:

    opts = PublishOptions(
        project_key=args.project,
        run_id=store.run_id,
        epic_type=args.epic_type,
        feature_type=args.feature_type,
        story_type=args.story_type,
        feature_mode=args.feature_mode,
        story_points_field=args.story_points_field,
        extra_labels=tuple(args.label),
        max_issues=args.max_issues,
    )
    publisher = JiraPublisher(client, store.path(service.MANIFEST_FILE), events=store.events)

    try:
        plan = publisher.prepare(backlog, opts)
        _print_plan(plan, out)
        if not args.apply:
            print("\nDry run: nothing was created. Add --apply to create these issues.", file=out)
            return EXIT_OK

        os_user = getpass.getuser()
        approver = args.approver or os_user
        if not args.yes:
            print(
                f"\nType the project key ({args.project}) to create {len(plan.issues)} issues: ",
                end="",
                file=out,
                flush=True,
            )
            if stdin.readline().strip() != args.project:
                print("Not confirmed. Nothing was created.", file=out)
                return EXIT_BLOCKED
        store.write_json(service.PLAN_FILE, plan.to_dict())
        approval = service.record_approval(
            store,
            plan_digest=plan.digest,
            project=args.project,
            issues=len(plan.issues),
            approver=approver,
            method="--yes flag" if args.yes else "typed project key",
            os_user=os_user,
            interactive=bool(stdin.isatty()),
            backlog_digest=current,
        )
        # exactly the plan shown and approved; the approval hash goes into every issue
        report = publisher.execute(plan, anchor=approval["hash"])
    except (PublishError, JiraError) as exc:
        store.events.append(
            "jira.failed", actor="system:jira-publisher", payload={"error": str(exc)}
        )
        print(f"Publish failed: {exc}", file=out)
        if args.apply:
            print(
                "Issues created so far are saved in jira-manifest.json; re-run to resume.", file=out
            )
        return EXIT_ERROR

    print(
        f"\nCreated {len(report.created)} issue(s); "
        f"{len(report.skipped)} already existed; "
        f"{len(report.reconciled)} recovered after an uncertain write.",
        file=out,
    )
    for local_id, key in {**report.skipped, **report.reconciled, **report.created}.items():
        print(f"  {local_id:<10} {key}", file=out)
    print(f"Approval record (also in each new issue): {approval['hash']}", file=out)
    print(f"Evidence head: {store.events.head}", file=out)
    return EXIT_OK


def _print_plan(plan: PublishPlan, out: TextIO) -> None:
    for w in plan.warnings:
        print(f"Note: {w}", file=out)
    counts: dict[str, int] = {}
    for issue in plan.issues:
        counts[issue.issue_type] = counts.get(issue.issue_type, 0) + 1
    summary = ", ".join(f"{n} {t}" for t, n in counts.items())
    print(f"Plan ({plan.feature_mode} mode, project {plan.project_key}): {summary}", file=out)
    for issue in plan.issues:
        indent = {"epic": "", "feature": "  ", "story": "    "}[issue.level]
        if plan.feature_mode == "label" and issue.level == "story":
            indent = "  "
        pts = f" [{issue.story_points}]" if issue.story_points else ""
        print(f"  {indent}{issue.local_id:<9} {issue.issue_type:<8} {issue.summary}{pts}", file=out)


# --- import ------------------------------------------------------------------------------


def cmd_import(args: argparse.Namespace, out: TextIO = sys.stdout) -> int:
    """Run a hand-written backlog through the same gate, review files and evidence trail."""
    try:
        backlog = Backlog.model_validate_json(args.backlog_file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        print(f"File not found: {args.backlog_file}", file=out)
        return EXIT_ERROR
    except (ValidationError, json.JSONDecodeError) as exc:
        print(
            f"{args.backlog_file} is not a valid backlog:\n{service.validation_summary(exc)}",
            file=out,
        )
        return EXIT_ERROR

    findings = lint(backlog)
    store = RunStore(args.runs_dir)
    service.save_limits(store, Limits())
    author = f"human:{getpass.getuser()}"
    store.events.append(
        "run.started", actor=author, payload={"source": "import", "file": str(args.backlog_file)}
    )
    service.save_backlog(store, backlog)
    store.events.append(
        "intake.planned",
        actor=author,
        payload={
            "backlog_digest": digest(backlog.model_dump()),
            "counts": backlog.counts(),
            "source": "import",
            "publishable": not has_errors(findings),
        },
    )
    c = backlog.counts()
    print(
        f"Run {store.run_id}: imported {c['epics']} epics, {c['features']} features, "
        f"{c['stories']} stories.",
        file=out,
    )
    print(f"Review: {store.path('backlog.md')}", file=out)
    if has_errors(findings):
        for f in findings:
            if f.severity == "error":
                print(f"  error {f.ref}: {f.message}", file=out)
        return EXIT_BLOCKED
    print(f"Next: vigilant intake publish --run {store.dir} --project <KEY>", file=out)
    print(f"Evidence head: {store.events.head}", file=out)
    return EXIT_OK


# --- verify ------------------------------------------------------------------------------


def cmd_verify(args: argparse.Namespace, out: TextIO = sys.stdout) -> int:
    try:
        store = RunStore.open(args.run)
    except FileNotFoundError as exc:
        print(str(exc), file=out)
        return EXIT_ERROR
    ok, message = store.events.verify(expect_head=args.expect_head)
    print(message, file=out)
    return EXIT_OK if ok else EXIT_ERROR


def cmd_delivery_plan(
    args: argparse.Namespace, *, llm: StructuredLLM | None = None, out: TextIO = sys.stdout
) -> int:
    from ..delivery.planner import DeliveryPlanner, PlannerError
    from ..delivery.service import save_delivery
    from ..intake.quality import lint as lint_backlog

    try:
        store = RunStore.open(args.run)
        raw = store.path("backlog.json").read_text(encoding="utf-8")
        backlog = Backlog.model_validate_json(raw)
    except (FileNotFoundError, ValidationError, json.JSONDecodeError) as exc:
        print(f"Cannot read the run: {exc}", file=out)
        return EXIT_ERROR
    if has_errors(lint_backlog(backlog)):
        print("Blocked: the backlog still fails the intake gate.", file=out)
        return EXIT_BLOCKED
    if llm is None:
        try:
            llm = ClaudeLLM(provider=args.provider, model=args.model, aws_region=args.aws_region)
        except (LLMError, anthropic.AnthropicError) as exc:
            print(f"Cannot reach Claude: {exc}", file=out)
            return EXIT_ERROR

    def save_attempt(attempt: int, draft, _findings) -> None:
        store.write_json(f"attempts/delivery-{attempt}.json", draft.model_dump())

    planner = DeliveryPlanner(
        llm,
        effort=args.effort,
        events=store.events,
        on_attempt=save_attempt,
    )
    try:
        result = planner.plan(backlog)
    except (LLMError, PlannerError, anthropic.AnthropicError) as exc:
        print(f"Planning failed: {exc}", file=out)
        return EXIT_ERROR
    save_delivery(store, backlog, result)
    print(f"Review: {store.path('delivery-plan.md')}", file=out)
    return EXIT_OK if result.passed else EXIT_BLOCKED


def cmd_design_draft(
    args: argparse.Namespace, *, llm: StructuredLLM | None = None, out: TextIO = sys.stdout
) -> int:
    from ..delivery.service import load_delivery
    from ..design.planner import DesignPlanner, PlannerError
    from ..design.service import save_design

    try:
        store = RunStore.open(args.run)
        raw = store.path("backlog.json").read_text(encoding="utf-8")
        backlog = Backlog.model_validate_json(raw)
        plan, plan_findings = load_delivery(store, backlog)
        pattern = read_text_file(args.pattern_file, "pattern file")
    except UserFacingError as exc:
        print(str(exc), file=out)
        return EXIT_ERROR
    except (FileNotFoundError, ValidationError, json.JSONDecodeError) as exc:
        print(f"Cannot read the run: {exc}", file=out)
        return EXIT_ERROR
    if has_errors(plan_findings):
        print("Blocked: the delivery plan does not pass its gate.", file=out)
        return EXIT_BLOCKED
    if llm is None:
        try:
            llm = ClaudeLLM(provider=args.provider, model=args.model, aws_region=args.aws_region)
        except (LLMError, anthropic.AnthropicError) as exc:
            print(f"Cannot reach Claude: {exc}", file=out)
            return EXIT_ERROR

    def save_attempt(attempt: int, draft, _findings) -> None:
        store.write_json(f"attempts/design-{attempt}.json", draft.model_dump())

    planner = DesignPlanner(llm, effort=args.effort, events=store.events, on_attempt=save_attempt)
    try:
        result = planner.design(pattern=pattern, plan=plan, backlog=backlog)
    except (LLMError, PlannerError, anthropic.AnthropicError) as exc:
        print(f"Design failed: {exc}", file=out)
        return EXIT_ERROR
    save_design(
        store,
        result,
        plan=plan,
        pattern_text=pattern,
        pattern_digest=digest(pattern.encode()),
    )
    print(f"Review: {store.path('design.md')}", file=out)
    return EXIT_OK if result.passed else EXIT_BLOCKED


def _reviewed_run(args: argparse.Namespace, out: TextIO):
    """Load a run whose plan and design both passed. Returns None when the caller should stop."""
    from ..delivery.service import load_delivery
    from ..design.service import load_design

    try:
        store = RunStore.open(args.run)
        raw = store.path("backlog.json").read_text(encoding="utf-8")
        backlog = Backlog.model_validate_json(raw)
        plan, plan_findings = load_delivery(store, backlog)
        design, design_findings = load_design(store, backlog, plan)
    except (FileNotFoundError, ValidationError, json.JSONDecodeError) as exc:
        print(f"Cannot read the run: {exc}", file=out)
        return EXIT_ERROR
    if has_errors(plan_findings) or has_errors(design_findings):
        print("Blocked: the plan or the design does not pass its gate.", file=out)
        return EXIT_BLOCKED
    return store, backlog, plan, design


def _llm_or_none(args, llm, out) -> StructuredLLM | None:
    if llm is not None:
        return llm
    try:
        return ClaudeLLM(provider=args.provider, model=args.model, aws_region=args.aws_region)
    except (LLMError, anthropic.AnthropicError) as exc:
        print(f"Cannot reach Claude: {exc}", file=out)
        return None


def cmd_develop(
    args: argparse.Namespace, *, llm: StructuredLLM | None = None, out: TextIO = sys.stdout
) -> int:
    from ..develop.planner import DevelopPlanner, PlannerError
    from ..ship.implement import commit_build
    from ..ship.workspace import init_product

    loaded = _reviewed_run(args, out)
    if isinstance(loaded, int):
        return loaded
    store, backlog, plan, design = loaded
    model = _llm_or_none(args, llm, out)
    if model is None:
        return EXIT_ERROR

    def save_attempt(attempt: int, draft, _findings) -> None:
        store.write_json(f"attempts/develop-{attempt}.json", draft.model_dump())

    planner = DevelopPlanner(
        model, effort=args.effort, events=store.events, on_attempt=save_attempt
    )
    try:
        result = planner.draft(backlog=backlog, plan=plan, design=design)
    except (LLMError, PlannerError, anthropic.AnthropicError) as exc:
        print(f"Develop failed: {exc}", file=out)
        return EXIT_ERROR
    if not result.passed:
        print("Blocked: the source is outside src/.", file=out)
        return EXIT_BLOCKED
    workspace = store.path("workspace")
    if not (workspace / ".git").exists():
        init_product(workspace)
    _findings, sha = commit_build(workspace, result.draft, store, role="implementer")
    print(f"Source commit: {sha}", file=out)
    print("Next: vigilant test draft --run", store.dir, file=out)
    return EXIT_OK if sha else EXIT_BLOCKED


def cmd_test(
    args: argparse.Namespace, *, llm: StructuredLLM | None = None, out: TextIO = sys.stdout
) -> int:
    from ..ship.implement import commit_build, read_source
    from ..test_author.planner import PlannerError, TestAuthor

    loaded = _reviewed_run(args, out)
    if isinstance(loaded, int):
        return loaded
    store, backlog, plan, design = loaded
    workspace = store.path("workspace")
    changeset = read_source(workspace) if workspace.is_dir() else []
    if not changeset:
        print("Blocked: run the develop agent before the test agent.", file=out)
        return EXIT_BLOCKED
    model = _llm_or_none(args, llm, out)
    if model is None:
        return EXIT_ERROR

    def save_attempt(attempt: int, draft, _findings) -> None:
        store.write_json(f"attempts/test-{attempt}.json", draft.model_dump())

    author = TestAuthor(model, effort=args.effort, events=store.events, on_attempt=save_attempt)
    try:
        result = author.author(backlog=backlog, plan=plan, design=design, changeset=changeset)
    except (LLMError, PlannerError, anthropic.AnthropicError) as exc:
        print(f"Test author failed: {exc}", file=out)
        return EXIT_ERROR
    if not result.passed:
        print(
            "Blocked: every planned criterion needs a real assertion under tests/.",
            file=out,
        )
        return EXIT_BLOCKED
    _findings, sha = commit_build(
        workspace, result.draft, store, role="test-author", backlog=backlog, plan=plan
    )
    print(f"Test commit: {sha}", file=out)
    return EXIT_OK if sha else EXIT_BLOCKED


def cmd_pipeline(args: argparse.Namespace, out: TextIO = sys.stdout) -> int:
    from ..pipeline import run_from_files

    try:
        for path, what in (
            (args.backlog_file, "backlog file"),
            (args.plan_file, "plan file"),
            (args.design_file, "design file"),
            (args.pattern_file, "pattern file"),
        ):
            read_text_file(path, what)
        if not args.impl_dir.is_dir():
            raise UserFacingError(f"The implementation folder {args.impl_dir} was not found.")
    except UserFacingError as exc:
        print(str(exc), file=out)
        return EXIT_ERROR
    try:
        result = run_from_files(
            runs_dir=args.runs_dir,
            backlog_file=args.backlog_file,
            plan_file=args.plan_file,
            design_file=args.design_file,
            pattern_file=args.pattern_file,
            impl_dir=args.impl_dir,
            # Self-asserted: the OS login, which the environment controls (ADR-0012).
            requested_by=f"human:{getpass.getuser()}",
        )
    except (ValidationError, json.JSONDecodeError) as exc:
        print(f"A reviewed file did not match its schema: {exc}", file=out)
        return EXIT_ERROR
    print(result.message, file=out)
    print(f"Run: {result.run_dir}", file=out)
    if result.prod_sha:
        print(f"Prod: {result.prod_sha}", file=out)
    return EXIT_OK if result.status == "awaiting_release_approval" else EXIT_BLOCKED


def cmd_release(args: argparse.Namespace, out: TextIO = sys.stdout) -> int:
    from ..ship.promote import promote
    from ..ship.release import approve_release, demo_private_key, load_private_key

    try:
        store = RunStore.open(args.run)
    except FileNotFoundError:
        print(f"Run folder {args.run} was not found.", file=out)
        return EXIT_ERROR
    workspace = store.path("workspace")
    if args.command == "approve":
        try:
            key = demo_private_key(args.approver) if args.demo else load_private_key(args.key)
            approve_release(store, workspace, args.approver, key)
        except (OSError, ValueError) as exc:
            print(f"Not approved: {exc}", file=out)
            return EXIT_BLOCKED
        print(
            f"Release approved by {args.approver}. Prod moves on `vigilant release promote`.",
            file=out,
        )
        return EXIT_OK
    ok, message = promote(workspace, store)
    print(message, file=out)
    return EXIT_OK if ok else EXIT_BLOCKED


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.area == "ui":
            from .web.app import serve

            serve(port=args.port, runs_dir=args.runs_dir, open_browser=not args.no_browser)
            return EXIT_OK
        if args.area == "intake":
            handlers = {
                "plan": cmd_plan,
                "publish": cmd_publish,
                "import": cmd_import,
                "verify": cmd_verify,
            }
            return handlers[args.command](args)
        if args.area == "delivery":
            return cmd_delivery_plan(args)
        if args.area == "design":
            return cmd_design_draft(args)
        if args.area == "develop":
            return cmd_develop(args)
        if args.area == "test":
            return cmd_test(args)
        if args.area == "pipeline":
            return cmd_pipeline(args)
        if args.area == "release":
            return cmd_release(args)
        print(f"Unknown command {args.area}.", file=sys.stderr)
        return EXIT_ERROR
    except EvidenceError as exc:
        print(f"Stopped: {exc}\nRun `vigilant intake verify --run <folder>` for details.")
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
