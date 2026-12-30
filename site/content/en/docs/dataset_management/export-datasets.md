---
title: 'Export annotations and data from CVAT'
linkTitle: 'Export data from CVAT'
weight: 4
description: 'This section explains how to download datasets (including annotation, images, and metadata) from projects, tasks, and jobs.'
---

## Exporting dataset from a task

To export the dataset from the task, follow these steps:

1. Open Task.
2. Go to **Actions** > **Export task dataset.**
3. Choose the desired format from the list of available options.

4. (Optional) Toggle the **Save images** switch if you
   wish to include images in the export.

   {{% alert title="Note" color="primary" %}}
   The **Save images** option is a **paid feature**. {{< product-badge "online" >}}
   {{% /alert %}}

   ![Save images option](/images/export_job_as_dataset_dialog.png)

5. Input a name for the resulting `.zip` archive.

6. Click **OK** to initiate the export.

## Exporting dataset from a job

To export a dataset from Job follow these steps:

1. Navigate to **Menu** > **Export job dataset**.

   ![Export dataset](/images/export_job_as_dataset_menu.png)

2. Choose the desired format from the list of available options.

3. (Optional) Toggle the **Save images** switch
   if you wish to include images in the export.

   {{% alert title="Note" color="primary" %}}
   The **Save images** option is a **paid feature**. {{< product-badge "online" >}}
   {{% /alert %}}

   ![Save images option](/images/export_job_as_dataset_dialog.png)

4. Input a name for the resulting `.zip` archive.

5. Click **OK** to initiate the export.

## Where can I download the exported dataset?

Exports run in the background. In the top menu, select
{{< ilink "/docs/workspace/requests-page#statuses-for-requests-list" "Requests" >}} and find your export.

- **Queued** means the export is waiting to start. **In Progress** means it is running.
- **Finished** means the export is complete. For a local export, download the archive from the
  request menu before the date shown next to **Expires on**.
- **Failed** means the export could not finish. Check the error message on the card.

## Data export video tutorial

For more information on the process, see the following tutorial:

<iframe width="560" height="315" src="https://www.youtube.com/embed/gzjVpVV9orE?si=2tiBIqts8nk_byTH" title="YouTube video player" frameborder="0" allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share" allowfullscreen></iframe>
