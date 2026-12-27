---
title: 'Manual QA and Review'
linkTitle: 'Manual QA'
weight: 2
description: 'Guidelines on evaluating annotation quality in CVAT manually'
aliases:
  - /docs/manual/advanced/analytics-and-monitoring/manual-qa/
---

Use the **Review** workspace to report annotation problems in 2D and 3D jobs,
discuss corrections, and resolve issues.

See:

- [Review and report issues: review only mode](#review-and-report-issues-review-only-mode)
  - [Assigning reviewer](#assigning-reviewer)
  - [Reporting issues](#reporting-issues)
  - [Quick issue](#quick-issue)
  - [Assigning corrector](#assigning-corrector)
  - [Correcting reported issues](#correcting-reported-issues)
- [Review and report issues: review and correct mode](#review-and-report-issues-review-and-correct-mode)
- [Review 3D point clouds](#review-3d-point-clouds)
  - [Create a point or cuboid issue](#create-a-point-or-cuboid-issue)
  - [Report a cuboid annotation](#report-a-cuboid-annotation)
  - [Review Ground Truth conflicts in 3D](#review-ground-truth-conflicts-in-3d)
  - [Adjust an issue](#adjust-an-issue)
  - [Navigate issues and save a camera view](#navigate-issues-and-save-a-camera-view)
  - [Use related images](#use-related-images)
- [Issues navigation and interface](#issues-navigation-and-interface)
  - [Issues tab](#issues-tab)
  - [Issues workspace](#issues-workspace)
  - [Issues comments](#issues-comments)
- [Manual QA complete video tutorial](#manual-qa-complete-video-tutorial)

## Review and report issues: review only mode

Open the job and select **Review** from the workspace drop-down in the top-right
corner. The Controls sidebar shows the issue tools for the job. The following
example shows the 2D Review workspace.

![Review mode screen](/images/review_mode_screen.jpg)

### Assigning reviewer

{{% alert title="Note" color="primary" %}}
Reviewers can be assigned by project or task owner, assignee, and maintainer.
{{% /alert %}}

To assign a reviewer to the job, do the following:

1. Log in to the Owner or Maintainer account.
2. (Optional) If the person you wish to assign as a reviewer
   is not a member of **Organization**, you
   need to {{< ilink "/docs/account_management/organization#invite-members-into-organization"
     "Invite this person to the **Organization**" >}}.
3. Click on the **Assignee** field and select the reviewer.
4. From the **Stage** drop-down list, select **Validation**.

   ![Assigning reviewer](/images/image194.jpg)

### Reporting issues

To report an issue in a 2D job, follow these steps. For point clouds, see
[Review 3D point clouds](#review-3d-point-clouds).

1. Log in to the reviewer's account.
2. On the **Controls** sidebar, click **Open an issue** (![Open an issue button](/images/image195.jpg)).
3. Click on the area of the frame where the issue is occurring,
   and the **Issue report popup** will appear.

   ![Issue report window](/images/issue_report.jpg)

4. In the text field of the **Issue report popup**, enter the issue description.
5. Click **Submit**.

### Quick issue

The **Quick issue** function streamlines the review process.
It allows reviewers to efficiently select from a list of
previously created issues or add a new one,
facilitating a faster and more organized review.

![Quick issue](/images/image231.jpg)

To create a **Quick issue** in a 2D job, follow these steps.

1. Right-click on the area of the frame where the issue is occurring.
2. From the popup menu select one of the following:

   - **Open an issue...**: to create new issue.
   - **Quick issue: incorrect position**: to report incorrect position of the label.
   - **Quick issue: incorrect attribute**: to report incorrect attribute of the label.
   - **Quick issue...**: to open the list of issues that were reported by you before.

### Assigning corrector

{{% alert title="Note" color="primary" %}}
Only project owners and maintainers can assign reviewers.
{{% /alert %}}

To assign a corrector to the job, do the following:

1. Log in to the Owner or Maintainer account.
2. (Optional) If the person you wish to assign as a corrector
   is not a member of **Organization**, you
   need to {{< ilink "/docs/account_management/organization#invite-members-into-organization"
     "Invite this person to the **Organization**" >}}.
3. Click on the **Assignee** field and select the reviewer.
4. From the **Stage** drop-down list, select **Annotation**.

   ![Assigning corrector](/images/image194_1.jpg)

### Correcting reported issues

To correct the reported issue, do the following:

1. Log in to the corrector account.
2. Go to the reviewed job and open it.
3. Click on the issue report, to see details of
   what needs to be corrected.

   ![Issue report label](/images/issue_report_label.jpg)

4. Correct annotation.
5. Add a comment to the issue report and click **Resolve**.

   ![Issue report](/images/resolve_issue.jpg)

6. After all issues are fixed save work, go to the **Menu** select the **Change the job state** and
   change state to **Complete**.

   ![Change job status](/images/image197.jpg)

## Review and report issues: review and correct mode

A [reviewer](#assigning-reviewer) can switch workspaces to correct annotations.

To correct annotation issues as a reviewer, do the following:

1. Log in to the reviewer account.
2. Go to the assigned job and open it.
3. From the workspace drop-down in the top-right corner, select **Standard** for
   a 2D job or **Standard 3D** for a point-cloud job.

   ![Change job status](/images/switch_to_standard_mode.jpg)

## Review 3D point clouds

Open a 3D job and select **Review** from the workspace drop-down. Use the
**Perspective**, **Top**, **Side**, and **Front** views to inspect the point cloud.
Annotation geometry is read-only in **Review**. Switch to **Standard 3D** to edit
annotations and follow up on their issues.

![3D Review workspace with a red point marking a missing car and a hatched region marking a cuboid to check](/images/3d-review-workspace.jpg)

### Create a point or cuboid issue

Each issue applies to the current frame. Choose the tool in the **Controls** sidebar
that matches what you want to flag.

| Tool | Where to place it | How to place it |
| ---- | ----------------- | --------------- |
| **Create point issue** | Perspective, Top, Side, or Front | Single-click a point in the cloud or the surface of an annotation cuboid. |
| **Create cuboid issue** | Perspective | Double-click where you want to place the issue region. |

Use a point for a specific location and a cuboid for a volume, such as the area
where an annotation is missing. A point issue appears as a solid red dot. A
cuboid issue has red diagonal stripes with transparent gaps so you can see the
point cloud and annotation outlines through it.

Once the issue form opens, adjust the marker or region in **Top**, **Side**, or
**Front** if needed. Enter a description and click **Submit**.

<div class="ratio ratio-16x9">
  <video controls playsinline preload="none" poster="/videos/3d-review-create-issues.jpg"
         aria-label="Create a point issue and a cuboid issue in 3D Review">
    <source src="/videos/3d-review-create-issues.mp4" type="video/mp4">
    <a href="/videos/3d-review-create-issues.mp4">Create a point issue and a cuboid issue in 3D Review</a>
  </video>
</div>

### Report a cuboid annotation

1. Right-click the annotation cuboid in Perspective, Top, Side, or Front.
2. Choose **Open an issue...** to write a description, or choose a **Quick issue**
   to submit a preset description. The 3D menu includes presets for rotation and
   dimensions. It also offers a specific attribute when the label has attributes
   and a track identity preset for cuboid tracks.

Both menu actions copy the cuboid's geometry into an independent issue region on
the current frame. For a track, the region records the cuboid as it appears on
that frame. The issue stays at the recorded location as the annotation is edited.

![Quick issue menu for a cuboid track with the Color, Motion, and Visibility attributes](/images/3d-review-quick-issue.jpg)

### Review Ground Truth conflicts in 3D

{{< product-badge "online,enterprise" >}}

A **conflict** is a difference that CVAT found when comparing an annotation with
Ground Truth (GT). A **manual issue** is a discussion you open when you want
someone to check or correct the annotation.

Open an annotation job with a quality report that evaluates cuboids. If you
need to generate one, enable a
{{< ilink "/docs/qa-analytics/auto-qa#requirements-configuration" "cuboid requirement" >}}
and {{< ilink "/docs/qa-analytics/auto-qa#quality-analytics" "calculate a quality report" >}}.

1. In **Review**, open the **Issues** tab and turn on **Show Ground truth annotations and conflicts**.
   GT cuboids have dotted outlines. Conflict icons appear above the affected
   cuboids in **Perspective** and in an expanded **Top**, **Side**, or **Front** view.
2. Hover over an icon or a conflict in the list to highlight the affected cuboids.
   Click either one to focus the cameras. If another view covers **Perspective**,
   CVAT restores the grid.
3. Compare the cuboids in the orthographic views. Click the same conflict again
   to refocus after moving or zooming the camera. Press **Esc** or click the
   point cloud to clear the selection.

![Mismatching label selected in Issues, with the annotation and dotted Ground Truth cuboid shown together in all four views](/images/3d-review-label-conflict.jpg)

| Conflict | What to check |
| --- | --- |
| **Mismatching label** | Compare the annotation with the dotted GT cuboid. They match in space but have different labels. |
| **Missing annotation** | Inspect the dotted GT cuboid where CVAT found no matching annotation. |
| **Extra annotation** | Check whether the annotation belongs in the scene. CVAT found no matching GT cuboid. |

To turn a conflict into a manual issue, right-click the affected cuboid and
choose the **Quick issue** entry with the conflict description. For example,
if the annotation is missing, right-click the dotted GT cuboid and choose
**Quick issue: Missing annotation**. The new issue uses that cuboid's position,
size, and rotation on the current frame.

Resolving an issue does not update the quality report. To check a correction,
save the annotation changes, calculate a new report, and reopen the job.
If all cuboids referenced by a conflict are hidden or have been deleted, the
conflict stays in the list but you cannot select it.

<div class="ratio ratio-16x9">
  <video controls playsinline preload="none" poster="/videos/3d-review-ground-truth.jpg"
         aria-label="Create a quick issue for a missing annotation from a Ground Truth conflict">
    <source src="/videos/3d-review-ground-truth.mp4" type="video/mp4">
    <a href="/videos/3d-review-ground-truth.mp4">Create a quick issue for a missing annotation from a Ground Truth conflict</a>
  </video>
</div>

### Adjust an issue

Use the Top, Side, or Front view to adjust an issue's location.

- **Point issue.** Drag the marker to move it in the plane of the view.
- **Cuboid issue.** In **Review**, click the issue's label or region to select it.
  Drag the region to move it, or drag a corner handle to resize it. Nearby
  annotation cuboids stay visible so you can align the issue region with them.

Release the mouse button to apply the change. Press **Esc** during a drag to cancel
it. Use **Undo** and **Redo** for saved issue moves and resizes.

<div class="ratio ratio-16x9">
  <video controls playsinline preload="none" poster="/videos/3d-review-adjust-issues.jpg"
         aria-label="Move a point issue and move and resize a cuboid issue in the orthographic views">
    <source src="/videos/3d-review-adjust-issues.mp4" type="video/mp4">
    <a href="/videos/3d-review-adjust-issues.mp4">Move a point issue and move and resize a cuboid issue in the orthographic views</a>
  </video>
</div>

### Navigate issues and save a camera view

Open **Issues** in the right sidebar and click an issue to focus it and open its
discussion. The arrows jump to the previous or next frame with an issue.
When Ground Truth is on, they also stop on frames with conflicts.
You can also open a discussion by clicking the issue label in a point-cloud view.
Use the discussion to add a comment, resolve the issue, or reopen it.

To share the angle from which you spotted the problem, position the Perspective
camera and click **Save current view** in the issue discussion in **Review**.
You can save a new view for the same issue at any time from that workspace.
Once a view is saved, click **Restore review view** in **Review** or **Standard 3D**
to return to the saved camera angle and zoom.

<div class="ratio ratio-16x9">
  <video controls playsinline preload="none" poster="/videos/3d-review-camera-view.jpg"
         aria-label="Save a camera view in Review and restore it in Standard 3D">
    <source src="/videos/3d-review-camera-view.mp4" type="video/mp4">
    <a href="/videos/3d-review-camera-view.mp4">Save a camera view in Review and restore it in Standard 3D</a>
  </video>
</div>

### Use related images

{{< ilink "/docs/annotation/manual-annotation/utilities/contextual-images"
    "Calibrated related images" >}} show the same red points and hatched cuboid
issues projected onto the camera image. When Ground Truth is on, its projected
cuboids have dotted outlines. Use the point-cloud views to read issue labels
and inspect conflict icons.

Double-click a projected cuboid issue or annotation cuboid in a related image to
focus the Perspective camera. If the image is expanded, CVAT restores the grid
so you can see the focused cuboid. You can also double-click an annotation cuboid
in the **Objects** tab to reveal Perspective and focus it when another view is
expanded.

<div class="ratio ratio-16x9">
  <video controls playsinline preload="none" poster="/videos/3d-review-related-images.jpg"
         aria-label="Focus on a cuboid from a related image or the Objects tab">
    <source src="/videos/3d-review-related-images.mp4" type="video/mp4">
    <a href="/videos/3d-review-related-images.mp4">Focus on a cuboid from a related image or the Objects tab</a>
  </video>
</div>

## Issues navigation and interface

### Issues tab

The **Issues** tab in the right sidebar lists manual issues on the current frame.
In **Review**, you can also display conflicts from the job's quality report.

![Example of "Issues" tab with highlighted buttons and issue list](/images/image196_detrac.jpg)

The tab has the following elements.

| Element | Description |
| --- | --- |
| Arrows | Jump to the previous or next frame with an issue or, when Ground Truth is on, a conflict. |
| Hide all issues | Hide manual issue markers and labels on the canvas. Issues remain in the list. |
| Hide resolved issues | Hide resolved issues on the canvas and skip them during frame navigation. |
| Show Ground truth annotations and conflicts | Toggle reference annotations and conflicts in 2D or 3D Review. |

### Issues workspace

In the workspace, you can click on the issue, and add a
comment on the issue, remove (**Remove**) it, or resolve (**Resolve**) it.

![Example of "Issue" window with its settings](/images/image232.jpg)

To reopen the resolved issue, click **Reopen**.

In 2D, you can access multiple issues created in one
location by hovering over an issue and scrolling the mouse wheel.

![Example of scrolling by issues created in one location in interface](/images/issues_scroll.gif)

### Issues comments

You can add as many comments as needed to the issue.

In the Objects toolbar, only the first and last comments will be displayed

![Issue comment example](/images/issue_comments.png)

You can copy and paste comments text.

## Manual QA complete video tutorial

This video demonstrates the 2D review process.

<iframe width="560" height="315" src="https://www.youtube.com/embed/7HxCpjdQt-c?si=xIho-KJLv4b__tRo" title="YouTube video player" frameborder="0" allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share" allowfullscreen></iframe>
