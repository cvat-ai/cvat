### Fixed

- Improved validation and error messages for JSON Logic filters in list endpoints. The endpoints
  produced a 500 error or wrong results for invalid filters instead of clear error messages.
  (<https://github.com/cvat-ai/cvat/pull/11543>)
- Different interpretation of the `{"var": "<name>"}` term in JSON Logic filters, between
  a standalone term and an argument of `in` and comparison operators.
  (<https://github.com/cvat-ai/cvat/pull/11543>)
