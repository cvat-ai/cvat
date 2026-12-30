### Fixed

- Tracks could change when task annotations were split between jobs, e.g. on import into a task
  with several jobs: hidden objects became visible, rotation stayed constant until the end
  of a job, and mutable attribute values set in a previous job were lost
  (<https://github.com/cvat-ai/cvat/pull/11712>)
