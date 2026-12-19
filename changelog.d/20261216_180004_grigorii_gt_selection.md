### Fixed

- Random per-job Ground Truth selection now handles short final jobs with
  overlapping frames and accepts a count equal to the segment size.
- Creating a Ground Truth job for images or video without a frame selection
  method now returns a validation error instead of a server error.
  (<https://github.com/cvat-ai/cvat/pull/11623>)
