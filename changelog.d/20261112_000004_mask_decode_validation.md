### Fixed

- \[SDK\] The Python SDK could use excessive memory or raise `OverflowError` instead of `ValueError`
  when decoding a mask whose total run length exceeded its bounding box area.
  (<https://github.com/cvat-ai/cvat/pull/11478>)
