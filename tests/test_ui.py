from __future__ import annotations

from rich.console import Console


def test_plan_renders_hierarchy_context_changes_and_risks() -> None:
    from sphr2k_cli.ui import ChangeSet, OperationPlan, Risk, RiskLevel, render_plan

    console = Console(record=True, force_terminal=False, width=100)
    plan = OperationPlan(
        title="GitOps publish",
        context=(("checkout", "/tmp/gitops"), ("branch", "main")),
        changes=ChangeSet(added=2, modified=3, deleted=1, paths=("rendered/apps.yaml",)),
        risks=(Risk(RiskLevel.WARNING, "one rendered file will be deleted"),),
    )

    render_plan(console, plan)

    output = console.export_text()
    assert "GitOps publish" in output
    assert "checkout" in output
    assert "+2" in output
    assert "~3" in output
    assert "-1" in output
    assert "one rendered file will be deleted" in output


def test_blocking_risk_prevents_operation_execution() -> None:
    from sphr2k_cli.ui import OperationPlan, Risk, RiskLevel, run_operation

    plan = OperationPlan(title="publish", risks=(Risk(RiskLevel.BLOCKING, "mass deletion"),))
    called = False

    def execute() -> None:
        nonlocal called
        called = True

    result = run_operation(plan, execute, yes=True, dry_run=False, interactive=False)

    assert not called
    assert result.ok is False
    assert result.message == "mass deletion"
