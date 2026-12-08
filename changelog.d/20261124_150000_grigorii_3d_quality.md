### Added

- Ground truth quality assessment for 3D cuboids and interpolated track states,
  using volumetric IoU, configurable requirements, and existing job/task/project
  quality reports, with Ground Truth and Honeypots validation modes
  (<https://github.com/cvat-ai/cvat/pull/11557>)

### Changed

- Tasks and projects provide all 2D and 3D base quality requirements before Ground Truth
  is configured. Requirement types are grouped by dimension, and reports evaluate the
  requirements applicable to each task's data
  (<https://github.com/cvat-ai/cvat/pull/11557>)
