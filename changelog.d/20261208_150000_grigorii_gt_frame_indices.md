### Fixed

- Ground Truth jobs added through the API now use task frame indices in the validation layout,
  so frames can be excluded even when the task uses a start frame or frame step
  (<https://github.com/cvat-ai/cvat/pull/11557#discussion_r4800219743>)
- Task backups preserve excluded Ground Truth validation frames separately from deleted task frames
  (<https://github.com/cvat-ai/cvat/pull/11584>)
