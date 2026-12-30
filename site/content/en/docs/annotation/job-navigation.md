---
title: 'Job navigation'
linkTitle: 'Job navigation'
weight: 3
description: 'Find the project and task for a job and switch between jobs using the CVAT header.'
---

The CVAT header sits above the editor toolbar. It works the same way in the Annotation Editor
and the Audio Editor.

![CVAT header showing Warehouse / Sorting line 04 / Job #1221, job 4 of 7, and the navigation, sort, and filter controls](/images/job-navigation-header.png)

In this example, **Job #1221** is the fourth job in the current list.
Select **Sorting line 04** to open its task or **Warehouse** to open its project.
CVAT only shows links to resources you can access.

Hover over a breadcrumb or focus it with the keyboard to see the full name or job details.
Hover over or click the compass icon to open the **Browse** menu for Projects, Tasks, Jobs,
and other workspace pages.

## Switch between jobs

When you open a job from a list or a direct link, the arrows follow jobs in the current task
in descending ID order, excluding replicas. Filters and sorting from the list page stay on that page.

- Use **Previous job** and **Next job** beside the counter to move one job at a time.
- Use the outer arrows, **First job** and **Last job**, to jump to either end of the list.
- Hover over an arrow or focus it to preview the destination job and its available project and task names.
- To open a job in a new tab, middle-click the arrow or hold **Ctrl** (**Cmd** on Mac) while clicking.
  The new tab starts with the destination task’s default job order and filter.

## Filter and sort jobs

Use **Filter jobs** to choose which jobs the arrows navigate between, including jobs in
other tasks or projects. Use **Sort jobs** to choose the order, then select **Apply**.
The current job stays open.

If the current job falls outside the filter, the counter shows how many jobs match.
Select **Next job** to open the first match. With one result, **1 match** means you can jump
to that job, and **1/1** means you are already there.
