### Changed

- \[Server API\] The reported chunk type for original media chunks in simple Ground Truth 
  jobs of video tasks is now `imageset`
  (<https://github.com/cvat-ai/cvat/pull/11636>)

### Fixed

- Media chunks, both compressed and original ones, for simple Ground Truth jobs 
  in video tasks with static chunks (`use_cache=False` at task creation) created at task creation
  are now created as image archives. The server reported `imageset` for the compressed chunks, 
  which contradicted the video contents of the actual chunks.
  (<https://github.com/cvat-ai/cvat/pull/11636>)

- Media chunks and frames, both compressed and original ones, for simple Ground Truth jobs 
  created manually after task creation in tasks with static chunks 
  (`use_cache=False` at task creation) can now be downloaded from the server. This works for 
  the existing tasks too, a new chunk will be created on access.
  (<https://github.com/cvat-ai/cvat/pull/11636>)
