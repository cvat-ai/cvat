### Added

- \[SDK\] A new `config` parameter of `make_client()` to configure the created client
  (<https://github.com/cvat-ai/cvat/pull/10701>)

- \[SDK\] A new `timeout` parameter of `Configuration` to set or disable the default timeout
  of HTTP requests in the low-level API
  (<https://github.com/cvat-ai/cvat/pull/10701>)

- \[SDK\] A new `Config.request_timeout` option to set or disable the HTTP request timeout,
  and a `timeout` argument for `Client.wait_for_completion()` that bounds how long it
  polls a background request before raising `TimeoutError`. The time is checked between
  status requests
  (<https://github.com/cvat-ai/cvat/pull/10701>)

### Changed

- \[SDK\] A single number in the `_request_timeout` argument now sets both the connection
  and read timeouts, instead of limiting the total request time
  (<https://github.com/cvat-ai/cvat/pull/10701>)

- \[SDK\] `None` in the `_request_timeout` argument and in the `timeout` argument of
  `Downloader.download_file()` now means the timeout of the client. To disable the timeout,
  use `(None, None)`. `0` is no longer accepted
  (<https://github.com/cvat-ai/cvat/pull/10701>)

### Fixed

- \[SDK\] A client request could hang indefinitely on a silently-dropped
  keep-alive connection (e.g. closed by a load balancer or NAT). The client now
  enables TCP keepalive and applies a finite default request timeout, so such
  requests fail (and idempotent ones are retried) instead of blocking forever.
  The default timeout is 60 seconds for connection and 120 seconds for reading
  (<https://github.com/cvat-ai/cvat/pull/10701>)
