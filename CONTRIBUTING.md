# Contributing

Use a focused change with a reproducible test and a clear statement of the
affected feature. The core should run in an ordinary Python environment
without the complete original workflow or commercial hosts.

Keep session data, PNGs from real projects, document paths and credentials out
of commits and logs. Use small technical fixtures in tests. Preserve upstream
notices and identify copied/adapted source and changes.

Run the documented unit/HTTP/MCP tests and the UI checks. Distinguish simulated
SDK tests from actual SketchUp/Rhino execution. Report unrun checks honestly.
Do not automate model edits, use a user's private model for destructive tests,
or replay uncertain image generation requests.

Pull requests should explain the user-visible behavior, verification, known
limitations, source/installation changes and any newly introduced dependency.
