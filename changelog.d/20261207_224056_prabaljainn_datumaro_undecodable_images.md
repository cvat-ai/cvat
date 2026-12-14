### Fixed

- Importing a YOLO dataset failed with `AttributeError: 'NoneType' object has no attribute 'astype'`
  when the archive had an image that could not be decoded. The error now names that file
  (<https://github.com/cvat-ai/cvat/pull/11582>)
