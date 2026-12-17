### Added

- `is_active` field in the basic user object (owners, assignees, members), shown as "(deactivated)" in the UI
  (<https://github.com/cvat-ai/cvat/pull/XXXX>)

### Fixed

- Sign-in of a deactivated user through a social account or SSO
  returned a server error instead of a refusal
  (<https://github.com/cvat-ai/cvat/pull/XXXX>)
