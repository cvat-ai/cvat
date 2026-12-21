### Fixed

- Ground Truth jobs now preserve the original image format when serving frames and chunks
  generated on demand at original quality. Previously, the server converted images to JPEG,
  which could change pixel values
  (<https://github.com/cvat-ai/cvat/pull/11653>)
