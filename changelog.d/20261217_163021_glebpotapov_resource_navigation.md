### Added

- Header breadcrumbs link to accessible parent tasks and projects.
  By default, the previous and next arrows in the annotation editor navigate jobs in the current task
  in descending ID order, excluding replicas. The editor has its own filters and sorting for navigating
  across tasks and projects.
  (<https://github.com/cvat-ai/cvat/pull/11627>)

### Changed

- Returning to a project, task, or job list via the header menu or breadcrumbs restores the search, filters,
  sort order, page, and page size in the same browser tab. Opening a job does not apply the list's filters
  or sort order to job navigation.
  (<https://github.com/cvat-ai/cvat/pull/11627>)
