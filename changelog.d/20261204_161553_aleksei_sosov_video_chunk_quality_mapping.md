### Changed

- The image quality of a task is now mapped to the H.264 quantizer range 1..51
  for video chunks
  (<https://github.com/cvat-ai/cvat/pull/11559>)

### Fixed

- Video chunks encoded with the `libx264` fallback at quality 100 were lossless
  and could not be decoded by the SDK; they are now constrained baseline
  (<https://github.com/cvat-ai/cvat/pull/11559>)
