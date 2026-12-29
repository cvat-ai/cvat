<section data-cvat-editions="community,enterprise,saas">
  <h2 id="release-section-0-resize-3d-cuboids-one-axis-at-a-time">Resize 3D cuboids one axis at a time</h2>
  <p data-cvat-availability="true"><strong>Available in:</strong> All editions</p>
  <p>Drag a side handle in the <strong>Top</strong>, <strong>Side</strong>, or <strong>Front</strong> view to change a single dimension.
For example, you can fit a cuboid to the roof of a vehicle while keeping its length and width fixed.
For finer adjustments, the arrows in the size fields now change the value in steps of 0.1.</p>
<a href="resize-cuboid.gif">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="resize-cuboid.jpg">
    <img src="resize-cuboid.gif" style="max-height: 80vh" alt="Resizing a 3D cuboid by dragging its side handles">
  </picture>
</a>

</section>

<section data-cvat-editions="community,enterprise,saas">
  <h2 id="release-section-1-adjust-point-size-in-3d-views">Adjust point size in 3D views</h2>
  <p data-cvat-availability="true"><strong>Available in:</strong> All editions</p>
  <p>Open <strong>Settings → Workspace</strong> and move the <strong>Point cloud size</strong> slider.
Use smaller points to distinguish details in dense scans or larger points to see outlines in sparse scans.
The slider ranges from 80% to 120%, with 100% as the default.</p>
<ul class="nav nav-tabs" id="tabs-0" role="tablist">
  <li class="nav-item">
      <button class="nav-link active"
          id="tabs-00-00-tab" data-bs-toggle="tab" data-bs-target="#tabs-00-00" role="tab"
          aria-controls="tabs-00-00" aria-selected="true">
        80% point size
      </button>
    </li><li class="nav-item">
      <button class="nav-link"
          id="tabs-00-01-tab" data-bs-toggle="tab" data-bs-target="#tabs-00-01" role="tab"
          aria-controls="tabs-00-01" aria-selected="false">
        120% point size
      </button>
    </li>
</ul>
<div class="tab-content" id="tabs-0-content">
    <div class="tab-body tab-pane fade show active"
        id="tabs-00-00" role="tabpanel" aria-labelled-by="tabs-00-00-tab" tabindex="0">
        <a href="point-cloud-80.png">
  <img class="mh-100 my-0" src="point-cloud-80.png" alt="Vehicle point cloud at 80% point size">
</a>
    </div>
    <div class="tab-body tab-pane fade"
        id="tabs-00-01" role="tabpanel" aria-labelled-by="tabs-00-01-tab" tabindex="0">
        <a href="point-cloud-120.png">
  <img class="mh-100 my-0" src="point-cloud-120.png" alt="The same vehicle at 120% point size">
</a>
    </div>
</div>

</section>

<section data-cvat-editions="community,enterprise,saas">
  <h2 id="release-section-2-see-which-settings-apply-to-2d-and-3d-tasks">See which settings apply to 2D and 3D tasks</h2>
  <p data-cvat-availability="true"><strong>Available in:</strong> All editions</p>
  <p>The <strong>Workspace</strong> tab now shows <strong>2D</strong> and <strong>3D</strong> tags beside each setting.
For example, <strong>Point cloud size</strong> applies only to 3D tasks, while <strong>Focused object padding</strong> works in both.</p>
<a href="workspace-settings.png">
  <img class="mh-100" src="workspace-settings.png" alt="Workspace settings with 2D and 3D tags" loading="lazy">
</a>

</section>

<section data-cvat-editions="community,enterprise,saas">
  <h2 id="release-section-3-more-reliable-uploads-in-the-python-sdk">More reliable uploads in the Python SDK</h2>
  <p data-cvat-availability="true"><strong>Available in:</strong> All editions</p>
  <p>When a connection drops during an upload, the SDK checks how much data the server received.
It resets the retry counter whenever the server confirms progress, so intermittent errors are less likely
to interrupt a large upload.</p>

</section>

<p><a href="https://github.com/cvat-ai/cvat/releases/tag/v2.87.0">Full changelog on GitHub</a></p>
