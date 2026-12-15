### Added

- Quality reports for point cloud cuboids, including interpolated track states,
  with Ground Truth and Honeypots validation modes
  (<https://github.com/cvat-ai/cvat/pull/11557>)

### Changed

- Base quality requirements have fixed names. Their default names are reserved
  when creating or renaming custom requirements
  (<https://github.com/cvat-ai/cvat/pull/11557>)
- The task and job annotation APIs reject cuboids with non-finite coordinates
  or negative side lengths in 3D tasks
  (<https://github.com/cvat-ai/cvat/pull/11557>)
- The quality requirement API rejects changes of the parent requirement
  (<https://github.com/cvat-ai/cvat/pull/11557>)

### Fixed

- Original media chunks for Ground Truth jobs in video tasks, including statically
  stored chunks and jobs created during or after data upload
  (<https://github.com/cvat-ai/cvat/pull/11557>)
