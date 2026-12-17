### Fixed

- SDK `Task.remove_annotations` and `Job.remove_annotations` now emit a warning and delete
  nothing when given an empty ID sequence. Omitting `ids` or passing `None` still deletes
  all annotations.
  (<https://github.com/cvat-ai/cvat/pull/11488>)
