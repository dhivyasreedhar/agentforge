"""Human approval for write/admin-level tool calls. `AutoDenyApprovalPolicy` is the
safe default (nothing write-level ever runs unattended); `CliPromptApprovalPolicy`
actually asks a human via stdin, for interactive use.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from agentforge.core.models import ToolDefinition, ToolInvocation


@runtime_checkable
class ApprovalPolicy(Protocol):
    """Decides whether a single invocation of a tool that requires approval may
    proceed. Called only when `ToolDefinition.permission.requires_approval` is true
    and the invocation was not already `pre_approved`.
    """

    async def approve(self, definition: ToolDefinition, invocation: ToolInvocation) -> bool: ...


class AutoDenyApprovalPolicy:
    """Denies every approval request. The default when no human is attending —
    write/admin tools simply don't run rather than running unsupervised.
    """

    async def approve(self, definition: ToolDefinition, invocation: ToolInvocation) -> bool:
        return False


class AutoApproveApprovalPolicy:
    """Approves every request unconditionally. For tests and for operators who have
    already decided to trust every registered tool in a given run — never the
    default.
    """

    async def approve(self, definition: ToolDefinition, invocation: ToolInvocation) -> bool:
        return True


class CliPromptApprovalPolicy:
    """Prompts a human on stdin/stdout for each approval decision, for real
    interactive CLI use.
    """

    async def approve(self, definition: ToolDefinition, invocation: ToolInvocation) -> bool:
        print(f"\nApproval required: tool {definition.name!r} ({definition.permission.level})")
        print(f"  arguments: {invocation.arguments}")
        answer = input("Approve this call? [y/N] ").strip().lower()
        return answer in ("y", "yes")
