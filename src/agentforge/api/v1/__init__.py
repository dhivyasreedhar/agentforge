"""Phase 12's versioned `/v1/*` API surface. Each submodule is one `APIRouter`
exposing one of the request's named endpoint groups; `api/app.py` mounts every
router here with the `require_api_key` dependency and the `/v1` prefix.

Like `cli.py` and `agents.sdk`, these modules are a documented composition-root
exception (see `docs/ARCHITECTURE.md` Section 3): each wraps real functions from
whatever subpackage that endpoint group's data actually lives in, directly —
`agents.sdk`, `evaluation.*`, `memory.*`, `retrieval.*`, `tools.*`,
`scenarios.harness`, `ingestion.*`, `models.*`.
"""

from __future__ import annotations
