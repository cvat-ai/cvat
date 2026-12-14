### Fixed

- Importing a YOLO dataset could fail with `'NoneType' object has no attribute 'astype'` error
  when the archive had an image that could not be decoded. The error now names that file
  (<https://github.com/cvat-ai/cvat/pull/11582>)
