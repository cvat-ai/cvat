### Fixed

- \[SDK\] File downloads are now decoded when the server or a proxy responds with
  a `Content-Encoding`, instead of saving the encoded bytes
  (<https://github.com/cvat-ai/cvat/issues/11482>)
