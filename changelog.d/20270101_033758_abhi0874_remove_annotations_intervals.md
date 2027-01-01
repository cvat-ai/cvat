### Fixed

- \[SDK\] `Task.remove_annotations` and `Job.remove_annotations` now include
  interval annotations when deleting annotations by ID. Previously, interval
  IDs were silently ignored.
  (<https://github.com/cvat-ai/cvat/pull/11723>)
