### Fixed

- Reimporting Datumaro annotations could lose shapes when several honeypots in a job
  showed the same image or point clouds in different folders shared a filename.
  Repeated point cloud filenames could also prevent export to Sly Point Cloud.
  (<https://github.com/cvat-ai/cvat/pull/11656>)
