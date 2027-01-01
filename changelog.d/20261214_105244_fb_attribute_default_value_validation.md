### Fixed

- Label attributes can no longer be created with a default value that is invalid
  for the attribute type, such as an empty default value of a checkbox attribute.
  If the default value of a non-text attribute is not specified, the first attribute value is used
  (`false` for a checkbox attribute without values). Invalid default values
  that are already stored are replaced the same way
  (<https://github.com/cvat-ai/cvat/pull/11602>)

- Adding an attribute without the `mutable`, `input_type` or `values` field
  in a label `PATCH` request fails with a validation error instead of
  creating an invalid attribute or failing with a server error
  (<https://github.com/cvat-ai/cvat/pull/11602>)
