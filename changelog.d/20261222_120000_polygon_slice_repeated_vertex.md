### Fixed

- The slice tool could reject a valid cut or produce polygons with `NaN` coordinates
  when the sliced polygon had a repeated vertex, and could output a repeated vertex itself
  (<https://github.com/cvat-ai/cvat/issues/11663>)
