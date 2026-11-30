# configs/

Non-Python configuration data (as opposed to env-based settings in
`src/agentforge/core/config.py`): planner prompt templates, evaluation scenario
definitions, and similar. Empty for now — nothing in the codebase reads from this
directory yet. It's created here, ahead of content, because `docs/ROADMAP.md`'s later
phases (planning, evaluation) are known to need a place for this kind of file, and
introducing the directory later would just mean moving files, not a design change.
