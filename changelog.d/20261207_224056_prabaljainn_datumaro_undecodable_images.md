### Fixed

- Importing YOLO annotations failed with `AttributeError: 'NoneType' object has no attribute 'astype'`
  when the archive had an image that could not be decoded; the error now names that file
  (<https://github.com/cvat-ai/cvat/pull/11582>)
