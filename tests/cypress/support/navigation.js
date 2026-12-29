// Copyright (C) CVAT.ai Corporation
// SPDX-License-Identifier: MIT

/// <reference types="cypress" />

export const breadcrumb = '.cvat-header nav[aria-label="Breadcrumb"]';
export const browseButton = '.cvat-header button[aria-label="Browse"]';

export function setupNavigation() {
    const runId = Date.now();
    const projectName = `Breadcrumb navigation project ${runId}`;
    const projectTaskName = `Breadcrumb navigation project task ${runId}`;
    const standaloneTaskName = `Breadcrumb navigation standalone task ${runId}`;
    const label = { name: 'Object', attributes: [], type: 'any' };
    const resources = { projectName, projectTaskName, standaloneTaskName };

    function createTask(taskSpec) {
        return cy.readFile('mounted_file_share/images/image_1.jpg', null).then((image) => cy.window().then((win) => (
            cy.headlessCreateTask({ ...taskSpec, segment_size: 2 }, {
                client_files: Array.from({ length: 4 }, (_, index) => {
                    const number = String(index + 1).padStart(3, '0');
                    return new win.File([image], `frame-${number}.jpg`, { type: 'image/jpeg' });
                }),
                image_quality: 70,
                use_cache: true,
                use_zip_chunks: true,
            })
        )));
    }

    before(() => {
        cy.prepareUserSession();
        cy.headlessCreateProject({ name: projectName, labels: [label] }).then((project) => {
            resources.projectId = project.projectId;
            createTask({ name: projectTaskName, project_id: project.projectId }).then((task) => {
                resources.projectTask = task;
            });
        });
        createTask({ name: standaloneTaskName, labels: [label] }).then((task) => {
            resources.standaloneTask = task;
        });
    });

    after(() => {
        if (resources.projectId) cy.headlessDeleteProject(resources.projectId);
        if (resources.standaloneTask) cy.headlessDeleteTask(resources.standaloneTask.taskId);
    });

    return resources;
}
