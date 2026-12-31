# Security policy

Brick by Brick supports trusted local execution across Linux, macOS, and Windows. It does not provide OS isolation for untrusted users. Run it only with permissions appropriate to the project. Protect the memory authority key and isolate the task and memory directories.

If GitHub private vulnerability reporting is enabled for the repository, use that channel to report a concern. Otherwise request a private reporting route from the maintainer before sharing sensitive details. Include the version, affected component, observed behavior, impact and relevant redacted logs. Do not include credentials or private project data.

Supported versions and response times are not promised until the maintainer publishes a support policy. See the release audit for known limitations.

For v5.2.2, configure named checks only for trusted projects. Pin the project root and provision independent key material for strict memory deployments. Export paths (`b2b_export_dashboard`, `b2b_archive_export`) are restricted to `project_root`. A registered command can still load project code. Use separate operating system identities or isolated runners when required. Pause writers during recovery and snapshot capture. See `AUDIT_V5.2.1.md` and `CHANGELOG.md` for validation scope and limits.
