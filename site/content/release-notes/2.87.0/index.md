---
title: "CVAT 2.87.0: Finer control over 3D annotations"
description: "Resize cuboids one axis at a time and adjust point size to see the edges of objects more clearly."
date: 2026-12-22T17:08:05Z
version: "2.87.0"
announce: true
---

{{< release-section title="Resize 3D cuboids one axis at a time" >}}
Drag a side handle in the **Top**, **Side**, or **Front** view to change a single dimension.
For example, you can fit a cuboid to the roof of a vehicle while keeping its length and width fixed.
For finer adjustments, the arrows in the size fields now change the value in steps of 0.1.

<a href="resize-cuboid.gif">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="resize-cuboid.jpg">
    <img src="resize-cuboid.gif" style="max-height: 80vh" alt="Resizing a 3D cuboid by dragging its side handles">
  </picture>
</a>
{{< /release-section >}}

{{< release-section title="Adjust point size in 3D views" >}}
Open **Settings → Workspace** and move the **Point cloud size** slider.
Use smaller points to distinguish details in dense scans or larger points to see outlines in sparse scans.
The slider ranges from 80% to 120%, with 100% as the default.

{{< tabpane text=true >}}
{{< tab header="80% point size" >}}<a href="point-cloud-80.png">
  <img class="mh-100 my-0" src="point-cloud-80.png" alt="Vehicle point cloud at 80% point size">
</a>{{< /tab >}}
{{< tab header="120% point size" >}}<a href="point-cloud-120.png">
  <img class="mh-100 my-0" src="point-cloud-120.png" alt="The same vehicle at 120% point size">
</a>{{< /tab >}}
{{< /tabpane >}}
{{< /release-section >}}

{{< release-section title="See which settings apply to 2D and 3D tasks" >}}
The **Workspace** tab now shows **2D** and **3D** tags beside each setting.
For example, **Point cloud size** applies only to 3D tasks, while **Focused object padding** works in both.

<a href="workspace-settings.png">
  <img class="mh-100" src="workspace-settings.png" alt="Workspace settings with 2D and 3D tags" loading="lazy">
</a>
{{< /release-section >}}

{{< release-section title="More reliable uploads in the Python SDK" >}}
When a connection drops during an upload, the SDK checks how much data the server received.
It resets the retry counter whenever the server confirms progress, so intermittent errors are less likely
to interrupt a large upload.
{{< /release-section >}}

[Full changelog on GitHub](https://github.com/cvat-ai/cvat/releases/tag/v2.87.0)
