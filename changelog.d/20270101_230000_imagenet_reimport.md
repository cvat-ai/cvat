### Fixed

- Exporting to the `ImageNet 1.0` format with images could create extra directories,
  so that the dataset could not be imported back, and could lose images with the same name
  (<https://github.com/cvat-ai/cvat/pull/11721>)
