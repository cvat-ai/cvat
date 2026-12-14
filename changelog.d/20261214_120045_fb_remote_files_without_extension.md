### Fixed

- Tasks can be created from remote file URLs without a file extension,
  such as `https://example.com/images/12345`. The file type is taken from
  the `Content-Type` header of the response
  (<https://github.com/cvat-ai/cvat/pull/XXXXX>)
