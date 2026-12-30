### Added

- "(deactivated)" is shown after the username of a deactivated user everywhere
  the UI shows another user
  (<https://github.com/cvat-ai/cvat/pull/11711>)

- \[Server API\] `is_active` field in the user objects nested in other
  resources, such as owners, assignees and organization members, in API
  responses and webhook payloads
  (<https://github.com/cvat-ai/cvat/pull/11711>)

### Changed

- The dialog for transferring organization ownership no longer offers
  deactivated maintainers
  (<https://github.com/cvat-ai/cvat/pull/11711>)

### Fixed

- Clicking into the assignee field of a deactivated user and away could
  reassign the project, task or job to another user with a similar username
  (<https://github.com/cvat-ai/cvat/pull/11711>)
