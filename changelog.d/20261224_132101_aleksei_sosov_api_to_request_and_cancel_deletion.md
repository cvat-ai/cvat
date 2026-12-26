### Added

- \[Server API\] `POST /api/users/<id>/schedule_deletion` schedules the deletion
  of an account after a cooldown
  (<https://github.com/cvat-ai/cvat/pull/11685>)

- \[Server API\] `POST /api/auth/account-deletion/cancel` cancels a scheduled
  account deletion
  (<https://github.com/cvat-ai/cvat/pull/11685>)

- \[Server API\] `GET /api/server/configuration` returns the length of the
  account deletion cooldown
  (<https://github.com/cvat-ai/cvat/pull/11685>)

### Changed

- In the admin panel, users can be activated and deactivated only with the bulk actions
  (<https://github.com/cvat-ai/cvat/pull/11685>)
