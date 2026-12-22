### Fixed

- \[SDK\] PyTorch `ExtractBoundingBoxes` now includes the full extent of ellipse
  annotations instead of treating their center and radius endpoints as box corners.
  `ExtractBoundingBoxes` and `ExtractInstanceMasks` now raise `UnsupportedDatasetError`
  for bounding boxes with non-finite coordinates or non-positive dimensions in float32.
  (<https://github.com/cvat-ai/cvat/pull/11470>)
