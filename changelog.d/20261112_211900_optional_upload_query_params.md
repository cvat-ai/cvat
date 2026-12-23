### Fixed

- \[SDK\] The Python SDK's `Uploader.upload_file()` no longer raises `TypeError` when
  `query_params` is omitted or set to `None`, and leaves the caller's dictionary unchanged.
  (<https://github.com/cvat-ai/cvat/pull/11483>)
