### Fixed

- \[SDK\] The torchvision instance segmentation auto-annotation function no longer
  loses or truncates polygons for masks that touch an image edge
  (<https://github.com/cvat-ai/cvat/pull/11480>)

- \[SDK\] The torchvision instance segmentation auto-annotation function no longer
  produces zero-area polygons for thin objects
  (<https://github.com/cvat-ai/cvat/pull/11480>)

- \[SDK\] Polygons produced by the torchvision instance segmentation auto-annotation function
  are no longer shifted by half a pixel towards the top left corner of the image
  (<https://github.com/cvat-ai/cvat/pull/11480>)
