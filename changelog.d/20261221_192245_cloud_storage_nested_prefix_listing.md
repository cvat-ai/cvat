### Fixed

- Cloud storage content listing returned a wrong directory, and task creation could hang,
  when the cloud storage prefix had more nested directories than the requested directory
  (<https://github.com/cvat-ai/cvat/pull/11660>)
